"""Hikes people give Cairn directly: logged by hand or uploaded as GPX."""

from datetime import date, datetime, time, timedelta, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from geoalchemy2.shape import from_shape, to_shape
from pydantic import BaseModel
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
    User,
)
from app.services.gpx import GpxError, GpxTrack, parse_gpx
from app.services.matching import match_activity_to_route

router = APIRouter()

EARLIEST_HIKE = date(1900, 1, 1)
# About 100 m
SAME_PLACE_DEGREES = 0.001
# Room for the multipart wrapping around the file itself
MULTIPART_OVERHEAD_BYTES = 10 * 1024


class ManualLog(BaseModel):
    route_id: int
    hiked_on: date


def _result(activity: Activity, already_logged: bool) -> dict:
    return {
        "activity": activity.model_dump(exclude={"raw_polyline"}),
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
    # The hiker's "today" can be a day ahead of UTC.
    latest = datetime.now(timezone.utc).date() + timedelta(days=1)
    if not EARLIEST_HIKE <= log.hiked_on <= latest:
        raise HTTPException(status_code=400, detail="Pick a date that isn't in the future.")

    route = session.get(CanonicalRoute, log.route_id)
    if not route:
        raise HTTPException(status_code=404, detail="Trail not found")

    start_date = datetime.combine(log.hiked_on, time.min)
    # Logging the same trail and day again (e.g. a double tap) changes nothing.
    existing = session.exec(
        select(Activity).where(
            Activity.user_id == current_user.id,
            Activity.source == SOURCE_MANUAL,
            Activity.canonical_route_id == route.id,
            Activity.start_date == start_date,
        )
    ).first()
    if existing:
        return _result(existing, already_logged=True)

    activity = Activity(
        user_id=current_user.id,
        source=SOURCE_MANUAL,
        name=route.name,
        sport_type="Hike",
        start_date=start_date,
        canonical_route_id=route.id,
    )
    session.add(activity)
    session.commit()
    session.refresh(activity)
    return _result(activity, already_logged=False)


def _find_recording(
    track: GpxTrack, user: User, session: Session
) -> Optional[Activity]:
    """The same recording, if it was uploaded before or synced from Strava."""
    if not track.start:
        return None
    candidates = session.exec(
        select(Activity).where(
            Activity.user_id == user.id,
            Activity.raw_polyline.is_not(None),
            Activity.start_date == track.start,
        )
    ).all()
    # Time alone isn't enough: some tools write the same made-up time in every file.
    for activity in candidates:
        if to_shape(activity.raw_polyline).distance(track.line) < SAME_PLACE_DEGREES:
            return activity
    return None


async def _read_gpx_upload(
    request: Request, _: User = Depends(get_current_user)
) -> bytes:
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
        data = await file.read()
    if len(data) > settings.GPX_MAX_BYTES:
        raise too_large
    return data


@router.post(
    "/gpx",
    openapi_extra={
        "requestBody": {
            "required": True,
            "content": {
                "multipart/form-data": {
                    "schema": {
                        "type": "object",
                        "required": ["file"],
                        "properties": {"file": {"type": "string", "format": "binary"}},
                    }
                }
            },
        }
    },
)
def upload_gpx(
    data: bytes = Depends(_read_gpx_upload),
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
):
    """Log a recorded hike. Unless its track matches a trail, it goes to the staging area."""
    try:
        track = parse_gpx(data)
    except GpxError as e:
        raise HTTPException(status_code=400, detail=str(e))

    existing = _find_recording(track, current_user, session)
    if existing:
        return _result(existing, already_logged=True)

    activity = Activity(
        user_id=current_user.id,
        source=SOURCE_GPX,
        raw_polyline=from_shape(track.line, srid=4326),
        name=track.name or "GPX hike",
        sport_type="Hike",
        distance=track.distance_m,
        moving_time=track.moving_time_s,
        start_date=track.start,
    )
    session.add(activity)
    session.commit()
    match_activity_to_route(activity.id, session=session)
    session.refresh(activity)
    return _result(activity, already_logged=False)
