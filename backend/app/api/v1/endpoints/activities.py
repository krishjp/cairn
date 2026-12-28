"""Hikes people give Ometto directly: logged by hand or uploaded as GPX."""

import uuid
from datetime import date, datetime, time, timedelta, timezone
from typing import Annotated, Literal, NamedTuple, Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from geoalchemy2.shape import from_shape, to_shape
from pydantic import BaseModel, Field, StringConstraints
from sqlalchemy import case
from sqlmodel import Session, select
from starlette.datastructures import UploadFile

from app.api.deps import get_current_user
from app.core.config import settings
from app.core.db import get_session
from app.models.models import (
    SOURCE_GPX,
    SOURCE_MANUAL,
    Activity,
    CanonicalRoute,
    RouteProposal,
    SectionSuggestion,
    User,
    activity_fields,
)
from app.services.gpx import (
    MIN_STEP_M,
    RECORDED_STEP_M,
    GpxError,
    GpxTrack,
    parse_gpx,
)
from app.services.hike_page import describe_hike
from app.services.hikes import set_hidden
from app.services.reviews import averages, settle
from app.services.matching import (
    describe_suggestion,
    get_suggestion,
    is_whole_trail,
    leave_out_drive,
    match_activity_to_route,
    measure_on_trail,
    describe_part,
    trails_on_hike,
    without_repeats,
)
from app.services.proposals import (
    ProposalError,
    preview,
    propose,
    recheck,
    withdraw,
)
from app.services.ranking_service import lock_user
from app.services.recordings import (
    has_same_line,
    is_one_of_several,
    is_same_track,
    measure_again,
    off_trail_hikes,
    replace_track,
    unrank,
)
from app.services.sections import (
    MAX_NAME_LENGTH,
    SectionError,
    covers_whole,
    find_section,
    get_or_create_section,
    trail_length,
)

router = APIRouter()

EARLIEST_HIKE = date(1900, 1, 1)
# Longer than any thru-hike, and than the app's fields can say
MAX_MOVING_TIME_S = 1200 * 60 * 60
# About 100 m
SAME_PLACE_DEGREES = 0.001
# Allows only for rounding on the way through the database
SAME_LINE_DEGREES = 1e-7
# Room for the multipart wrapping around the file itself
MULTIPART_OVERHEAD_BYTES = 10 * 1024


class ManualLog(BaseModel):
    route_id: int
    hiked_on: date
    moving_time: Optional[int] = Field(default=None, ge=60, le=MAX_MOVING_TIME_S)


class HikeEdit(BaseModel):
    """
    What to change about a hike. What is left out stays; a null time means none.
    """

    hiked_on: Optional[date] = None
    moving_time: Optional[int] = Field(default=None, ge=60, le=MAX_MOVING_TIME_S)


class SectionChoice(BaseModel):
    """Changes to the suggested section. Anything left out stays as suggested."""

    start_m: Optional[float] = Field(default=None, allow_inf_nan=False)
    end_m: Optional[float] = Field(default=None, allow_inf_nan=False)
    name: Optional[str] = Field(default=None, max_length=MAX_NAME_LENGTH)


class TrailChoices(BaseModel):
    """The trails to rank, from those the hike went along."""

    trail_ids: list[int] = Field(min_length=1, max_length=20)


class OffTrailChoice(BaseModel):
    answer: Literal["keep", "unrank"]


class RouteName(BaseModel):
    name: Annotated[
        str,
        StringConstraints(
            strip_whitespace=True, min_length=3, max_length=MAX_NAME_LENGTH
        ),
    ]
    # Agreement to the estimate the preview showed, if the recording has a gap
    estimate_id: Optional[Annotated[str, StringConstraints(max_length=32)]] = None


def _result(activity: Activity, already_logged: bool) -> dict:
    return {
        "activity": activity_fields(activity),
        "route_id": activity.canonical_route_id,
        "already_logged": already_logged,
    }


@router.post("/manual")
def log_hike(
    log: ManualLog,
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
):
    """Log a hike on a known trail, without a track."""
    _check_day(log.hiked_on)

    route = session.get(CanonicalRoute, log.route_id)
    if not route:
        raise HTTPException(status_code=404, detail="Trail not found")

    start_date = datetime.combine(log.hiked_on, time.min)
    # Logging the same trail and day again (e.g. a double tap) keeps one hike, and
    # only a new time changes it.
    lock_user(current_user, session)
    existing = session.exec(
        select(Activity).where(
            Activity.user_id == current_user.id,
            Activity.source == SOURCE_MANUAL,
            Activity.canonical_route_id == route.id,
            Activity.start_date == start_date,
        )
    ).first()
    if existing:
        _unhide(existing, session)
        if log.moving_time:
            existing.moving_time = log.moving_time
            session.add(existing)
            session.commit()
            session.refresh(existing)
        return _result(existing, already_logged=True)

    activity = Activity(
        user_id=current_user.id,
        source=SOURCE_MANUAL,
        name=route.name,
        sport_type="Hike",
        start_date=start_date,
        moving_time=log.moving_time,
        canonical_route_id=route.id,
    )
    session.add(activity)
    session.commit()
    session.refresh(activity)
    return _result(activity, already_logged=False)


def _check_day(day: date) -> None:
    # The hiker's "today" can be a day ahead of UTC.
    latest = datetime.now(timezone.utc).date() + timedelta(days=1)
    if not EARLIEST_HIKE <= day <= latest:
        raise HTTPException(
            status_code=400, detail="Pick a date that isn't in the future."
        )


@router.put("/{activity_id}")
def edit_hike(
    activity_id: uuid.UUID,
    edit: HikeEdit,
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
):
    """Correct the day or time of one's own hike, however it was logged."""
    lock_user(current_user, session)
    activity = session.get(Activity, activity_id)
    if not activity or activity.user_id != current_user.id:
        raise HTTPException(status_code=404, detail="Hike not found.")
    if edit.hiked_on:
        _set_day(activity, edit.hiked_on, session)
    if "moving_time" in edit.model_fields_set:
        _set_time(activity, edit.moving_time)
    session.add(activity)
    session.commit()
    return {"status": "success"}


def _set_day(activity: Activity, day: date, session: Session) -> None:
    _check_day(day)
    by_hand = activity.source == SOURCE_MANUAL and not activity.part_of_id
    # A hand-logged hike is a calendar day. Noon keeps any other on it in most zones.
    start_date = datetime.combine(day, time.min if by_hand else time(12))
    if by_hand:
        # Logging keeps one hike for a trail and day, so moving one must too
        taken = session.exec(
            select(Activity.id).where(
                Activity.user_id == activity.user_id,
                Activity.source == SOURCE_MANUAL,
                Activity.canonical_route_id == activity.canonical_route_id,
                Activity.start_date == start_date,
                Activity.is_ignored.is_(False),
                Activity.id != activity.id,
            )
        ).first()
        if taken:
            raise HTTPException(
                status_code=409,
                detail="You already have a hike of this trail that day.",
            )
    # One recording can be on several trails, and was all hiked that day
    recording = activity.part_of_id or activity.id
    hikes = (Activity.id == recording) | (Activity.part_of_id == recording)
    for hike in session.exec(select(Activity).where(hikes)).all():
        if not hike.date_edited:
            hike.recorded_start = hike.start_date
            hike.date_edited = True
        hike.start_date = start_date
        session.add(hike)


def _set_time(activity: Activity, seconds: Optional[int]) -> None:
    if activity.on_trail_m is not None:  # Shows the time on its trail alone
        activity.on_trail_s = seconds
    else:
        activity.moving_time = seconds
        activity.elapsed_time = None  # It was measured around the old time
    activity.time_edited = True


def _unhide(activity: Activity, session: Session) -> None:
    """Logging a hidden hike again brings it back."""
    if activity.is_ignored:
        set_hidden(activity, False, session)
        session.commit()
        session.refresh(activity)


def _add_times(activity: Activity, track: GpxTrack, session: Session) -> None:
    """Uploading a file again adds the times that weren't kept at first."""
    if not track.times or (activity.track_times and activity.elapsed_time):
        return
    if activity.track_times:
        # Only the total is missing, and only the same track can give it
        if activity.source == SOURCE_GPX and has_same_line(activity, track):
            if not activity.time_edited:
                activity.elapsed_time = track.elapsed_time_s
            session.commit()
            session.refresh(activity)
        return
    if not has_same_line(activity, track):
        # GPS errors weren't left out at first, which never changes the ends
        saved = to_shape(activity.raw_polyline).coords
        same_ends = (saved[0], saved[-1]) == (
            track.line.coords[0],
            track.line.coords[-1],
        )
        if activity.source != SOURCE_GPX or not same_ends:
            return
        activity.raw_polyline = from_shape(track.line, srid=4326)
        activity.track_breaks = track.breaks or None
    activity.track_times = track.times
    if activity.source == SOURCE_GPX and not activity.time_edited:
        activity.elapsed_time = track.elapsed_time_s
    measure_again(activity, session)
    proposal = session.get(RouteProposal, activity.id)
    if proposal:  # The times can show a drive in it
        recheck(activity, proposal)
    session.commit()
    session.refresh(activity)


def _find_recording(
    track: GpxTrack,
    user: User,
    session: Session,
    recording_id: Optional[uuid.UUID] = None,
) -> Optional[Activity]:
    """The same recording, if it was uploaded before or synced from Strava."""
    if recording_id:
        known = session.exec(
            select(Activity).where(
                Activity.user_id == user.id, Activity.recording_id == recording_id
            )
        ).first()
        if known:
            return known
    # What the file said, even if the hiker has since corrected the day
    started = case(
        (Activity.date_edited, Activity.recorded_start), else_=Activity.start_date
    )
    same = [started == track.start]
    if not track.start:  # Nothing dates it, so only the very same line counts
        same = [started.is_(None), Activity.distance == track.distance_m]
    if recording_id:  # One with another id is another recording
        same.append(Activity.recording_id.is_(None))
    candidates = session.exec(
        select(Activity).where(
            Activity.user_id == user.id, Activity.raw_polyline.is_not(None), *same
        )
    ).all()
    # Time alone isn't enough: some tools write the same made-up time in every file.
    for activity in candidates:
        line = to_shape(activity.raw_polyline)
        if not track.start:
            if line.equals_exact(track.line, SAME_LINE_DEGREES):
                return activity
        elif line.distance(track.line) < SAME_PLACE_DEGREES:
            return activity
    return None


def _update_recording(
    activity: Activity, track: GpxTrack, recording_id: uuid.UUID, session: Session
) -> bool:
    """Whether the hike has a new track. One from Strava keeps the track it has."""
    activity.recording_id = recording_id  # It has none if an older app uploaded it
    if activity.source != SOURCE_GPX or is_same_track(activity, track):
        session.commit()
        session.refresh(activity)
        return False
    session.flush()
    replace_track(activity, track, session)
    session.refresh(activity)
    return True


class GpxUpload(NamedTuple):
    data: bytes
    recording_id: Optional[uuid.UUID] = None


async def _read_gpx_upload(
    request: Request, _: User = Depends(get_current_user)
) -> GpxUpload:
    """
    Read the uploaded file, refusing big ones before any of the body is read.
    A `File` parameter would accept the whole upload first, signed in or not.
    """
    too_large = HTTPException(
        status_code=413,
        detail=f"GPX files can be up to {settings.GPX_MAX_BYTES // (1024 * 1024)} MB.",
    )
    try:
        length = int(request.headers["content-length"])
    except (KeyError, ValueError):
        raise HTTPException(status_code=411, detail="Content-Length is required")
    if length > settings.GPX_MAX_BYTES + MULTIPART_OVERHEAD_BYTES:
        raise too_large

    async with request.form(max_files=1, max_fields=5) as form:
        file = form.get("file")
        if not isinstance(file, UploadFile):
            raise HTTPException(status_code=400, detail="Choose a GPX file to upload.")
        try:
            recording_id = form.get("recording_id")
            recording_id = uuid.UUID(recording_id) if recording_id else None
        except (AttributeError, ValueError):  # A file, or other text
            raise HTTPException(status_code=400, detail="recording_id must be a UUID.")
        data = await file.read()
    if len(data) > settings.GPX_MAX_BYTES:
        raise too_large
    return GpxUpload(data, recording_id)


GPX_UPLOAD_BODY = {
    "requestBody": {
        "required": True,
        "content": {
            "multipart/form-data": {
                "schema": {
                    "type": "object",
                    "required": ["file"],
                    "properties": {
                        "file": {"type": "string", "format": "binary"},
                        "recording_id": {"type": "string", "format": "uuid"},
                    },
                }
            }
        },
    }
}


@router.post(
    "/gpx",
    openapi_extra=GPX_UPLOAD_BODY,
)
def upload_gpx(
    upload: GpxUpload = Depends(_read_gpx_upload),
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
):
    """
    Log a recorded hike. Unless its track matches a trail, it goes to the staging area.
    With the `recording_id` of a hike this person has, that hike gets this track.
    `off_trail` says which trails it stays on, because they are ranked, although the
    new track doesn't follow them.
    """
    try:
        track = parse_gpx(
            upload.data, RECORDED_STEP_M if upload.recording_id else MIN_STEP_M
        )
    except GpxError as e:
        raise HTTPException(status_code=400, detail=str(e))

    # Held until the commit, so the same file sent twice at once is saved once
    lock_user(current_user, session)
    recording_id = upload.recording_id
    existing = _find_recording(track, current_user, session, recording_id)
    if existing:
        updated = recording_id is not None and _update_recording(
            existing, track, recording_id, session
        )
        _unhide(existing, session)
        _add_times(existing, track, session)
        return {
            **_result(existing, already_logged=True),
            "updated": updated,
            "off_trail": off_trail_hikes(existing, session),
            "suggestion": describe_suggestion(existing, session),
        }

    activity = Activity(
        user_id=current_user.id,
        source=SOURCE_GPX,
        recording_id=recording_id,
        raw_polyline=from_shape(track.line, srid=4326),
        track_breaks=track.breaks or None,
        track_times=track.times,
        name=track.name or "GPX hike",
        sport_type="Hike",
        distance=track.distance_m,
        moving_time=track.moving_time_s,
        elapsed_time=track.elapsed_time_s,
        start_date=track.start,
    )
    session.add(activity)
    session.flush()  # Matching commits, so nobody finds this hike before it's matched
    match_activity_to_route(activity.id, session=session)
    session.refresh(activity)
    return {
        **_result(activity, already_logged=False),
        "updated": False,
        "off_trail": [],
        "suggestion": describe_suggestion(activity, session),
    }


@router.post("/{activity_id}/section")
def accept_section(
    activity_id: uuid.UUID,
    choice: Optional[SectionChoice] = None,
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
):
    """
    Put a hike on the trail suggested for it, or on the part of that trail it covers,
    adding that section if it is new.
    """
    # Locked so that a double tap waits, then gets the same answer
    activity = session.exec(
        select(Activity)
        .where(Activity.id == activity_id, Activity.user_id == current_user.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).first()
    if not activity:
        raise HTTPException(status_code=404, detail="Activity not found")

    if activity.canonical_route_id is not None:
        suggestion = session.get(SectionSuggestion, activity.id)
    else:
        suggestion = get_suggestion(activity, session)
        if not suggestion:
            raise HTTPException(
                status_code=400,
                detail="This hike doesn't follow part of a known trail.",
            )

    if suggestion and suggestion.route_id and not choice:
        trail = session.get(CanonicalRoute, suggestion.route_id)
        if is_whole_trail(suggestion, trail):
            if activity.canonical_route_id is None:
                activity.canonical_route_id = trail.id
                activity.match_confidence = 1.0  # Its owner said so
                leave_out_drive(activity, trail)
                session.add(activity)
                session.commit()
                session.refresh(activity)
            if activity.canonical_route_id == trail.id:  # Now, or accepted twice
                return _section_result(activity, created=False)

    start_m = end_m = None
    if suggestion and suggestion.route_id:
        choice = choice or SectionChoice()
        start_m = suggestion.start_m if choice.start_m is None else choice.start_m
        end_m = suggestion.end_m if choice.end_m is None else choice.end_m

    if activity.canonical_route_id is not None:
        same = start_m is not None and find_section(
            suggestion.route_id, *sorted((start_m, end_m)), session
        )
        if same and same.id == activity.canonical_route_id:  # Accepted twice
            return _section_result(activity, created=False)
        raise HTTPException(
            status_code=409, detail="This hike is already on another trail."
        )

    try:
        section, created = get_or_create_section(
            suggestion.route_id,
            start_m,
            end_m,
            choice.name,
            session,
            creator=current_user.id,
        )
    except SectionError as e:
        raise HTTPException(status_code=e.status, detail=str(e))
    activity.canonical_route_id = section.id
    activity.match_confidence = 1.0  # Its owner said so
    leave_out_drive(activity, section)
    session.add(activity)
    session.commit()
    session.refresh(activity)
    return _section_result(activity, created)


def _section_result(activity: Activity, created: bool) -> dict:
    return {
        "activity": activity_fields(activity),
        "route_id": activity.canonical_route_id,
        "created": created,
    }


@router.get("/{activity_id}")
def get_hike(
    activity_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
):
    """A hike on a trail, with its review and a map if this person may see one."""
    hike = describe_hike(activity_id, current_user, session)
    if not hike:
        raise HTTPException(status_code=404, detail="Hike not found.")
    return hike


@router.get("/{activity_id}/trails")
def get_trails_on_hike(
    activity_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
):
    """The trails a recorded hike went along, to choose which to rank."""
    activity = session.get(Activity, activity_id)
    if not activity or activity.user_id != current_user.id:
        raise HTTPException(status_code=404, detail="Activity not found")
    return [
        {
            **describe_part(trail, fit.start_m, fit.end_m, session),
            "share": round(fit.on_trail, 2),
        }
        for trail, fit in without_repeats(activity, trails_on_hike(activity, session))
    ]


@router.post("/{activity_id}/trails")
def choose_trails(
    activity_id: uuid.UUID,
    choices: TrailChoices,
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
):
    """
    Put a hike on several of the trails it went along. The recording goes on the one
    it covers most of, and each other trail gets an activity that is part of it.
    """
    # In the same order as an upload: adding a hike also needs the hiker's row
    lock_user(current_user, session)
    # Locked so that a double tap waits, then gets the same answer
    activity = session.exec(
        select(Activity)
        .where(Activity.id == activity_id, Activity.user_id == current_user.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).first()
    if not activity:
        raise HTTPException(status_code=404, detail="Activity not found")

    wanted = set(choices.trail_ids)
    chosen = [f for f in trails_on_hike(activity, session) if f[0].id in wanted]
    if len(chosen) != len(wanted):
        raise HTTPException(
            status_code=400, detail="This hike doesn't go along all of those trails."
        )

    routes = {}
    try:
        # Making a section locks its trail, so everyone takes them in the same order
        for trail, fit in sorted(chosen, key=lambda f: f[0].id):
            routes[trail.id] = trail
            if not covers_whole(fit.start_m, fit.end_m, trail_length(trail)):
                routes[trail.id], _ = get_or_create_section(
                    trail.id,
                    fit.start_m,
                    fit.end_m,
                    None,
                    session,
                    creator=current_user.id,
                )
    except SectionError as e:
        raise HTTPException(status_code=e.status, detail=str(e))
    route_ids = [routes[trail.id].id for trail, _ in chosen]

    can_move = activity.is_off_trail and not is_one_of_several(activity, session)
    if activity.canonical_route_id is not None and not can_move:
        others = session.exec(
            select(Activity.canonical_route_id).where(
                Activity.part_of_id == activity.id
            )
        ).all()
        if {activity.canonical_route_id, *others} != set(route_ids):
            raise HTTPException(
                status_code=409, detail="This hike is already on another trail."
            )
        return {"route_ids": route_ids}  # Chosen twice

    before = averages(
        current_user.id, {activity.canonical_route_id, route_ids[0]}, session
    )
    activity.canonical_route_id = route_ids[0]
    activity.is_off_trail = False
    activity.match_confidence = 1.0  # Its owner said so
    activity.on_trail_m, activity.on_trail_s = measure_on_trail(
        activity, routes[chosen[0][0].id]
    )
    session.add(activity)
    for trail, _ in chosen[1:]:
        route = routes[trail.id]
        distance, moving_time = measure_on_trail(activity, route)
        session.add(
            Activity(
                user_id=activity.user_id,
                source=SOURCE_MANUAL,
                part_of_id=activity.id,
                name=activity.name,
                sport_type=activity.sport_type,
                start_date=activity.start_date,
                distance=distance,
                moving_time=moving_time,
                canonical_route_id=route.id,
                match_confidence=1.0,
                is_ignored=activity.is_ignored,
            )
        )
    settle(current_user.id, before, session)
    session.commit()
    return {"route_ids": route_ids}


@router.post("/{activity_id}/off-trail")
def answer_off_trail(
    activity_id: uuid.UUID,
    choice: OffTrailChoice,
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
):
    """
    What to do with a ranked hike that was trimmed off its trail: keep it as it is, or
    delete the ranking and look for its trail again. Another trail goes through
    `/strava/promote` or `/{activity_id}/trails`. Answering twice changes nothing.
    """
    lock_user(current_user, session)
    activity = session.exec(
        select(Activity)
        .where(Activity.id == activity_id, Activity.user_id == current_user.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).first()
    if not activity:
        raise HTTPException(status_code=404, detail="Activity not found")
    if activity.is_off_trail:
        if choice.answer == "unrank":
            unrank(activity, current_user, session)
        else:
            activity.is_off_trail = False
            session.commit()
        session.refresh(activity)
    return {"route_id": activity.canonical_route_id}


@router.get("/{activity_id}/proposal/preview")
def preview_route(
    activity_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
):
    """The route with any gap estimated from mapped paths, to check before sending."""
    try:
        return preview(activity_id, current_user, session)
    except ProposalError as e:
        raise HTTPException(status_code=e.status, detail=str(e))


@router.put("/{activity_id}/proposal")
def propose_route(
    activity_id: uuid.UUID,
    route: RouteName,
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
):
    """Name the route of a recorded hike, for an admin to approve."""
    try:
        return propose(
            activity_id, route.name, current_user, session, route.estimate_id
        )
    except ProposalError as e:
        raise HTTPException(status_code=e.status, detail=str(e))


@router.delete("/{activity_id}/proposal")
def withdraw_route(
    activity_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
):
    """Take back a route that hasn't been approved."""
    try:
        withdraw(activity_id, current_user, session)
    except ProposalError as e:
        raise HTTPException(status_code=e.status, detail=str(e))
    return {"status": "success"}
