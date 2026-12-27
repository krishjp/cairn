"""A recording from the phone that arrives again, perhaps trimmed since."""

from typing import Optional

from geoalchemy2.shape import from_shape, to_shape
from sqlmodel import Session, delete, select

from app.models.models import (
    Activity,
    CanonicalRoute,
    HikeReview,
    RouteProposal,
    SectionSuggestion,
    User,
    UserRouteRating,
)
from app.services.gpx import GpxTrack
from app.services.matching import (
    find_match,
    fit_hike,
    hike_line,
    match_activity_to_route,
    measure_on_trail,
)
from app.services.proposals import recheck
from app.services.ranking_service import delete_rating
from app.services.sections import covers_whole
from app.services.trail_line import TrailLine


def is_same_track(activity: Activity, track: GpxTrack) -> bool:
    """Not by its distance and time, since how those are measured can change."""
    return (
        (activity.recorded_start if activity.date_edited else activity.start_date)
        == track.start
        and (activity.track_breaks or []) == track.breaks
        and has_same_line(activity, track)
    )


def has_same_line(activity: Activity, track: GpxTrack) -> bool:
    return to_shape(activity.raw_polyline).coords[:] == track.line.coords[:]


def _parts_of(activity: Activity, session: Session) -> list[Activity]:
    return session.exec(
        select(Activity).where(Activity.part_of_id == activity.id)
    ).all()


def _follows(activity: Activity, recording: Activity, session: Session) -> bool:
    """Whether a recording covers all of the trail that a hike from it is on."""
    route = session.get(CanonicalRoute, activity.canonical_route_id)
    trail = TrailLine.of(route.geometry)
    fit = fit_hike(hike_line(recording), trail)
    return bool(
        fit and fit.is_hiked and covers_whole(fit.start_m, fit.end_m, trail.length)
    )


def _is_ranked(activity: Activity, session: Session) -> bool:
    key = activity.user_id, activity.canonical_route_id
    return session.get(UserRouteRating, key) is not None


def measure_again(activity: Activity, session: Session) -> None:
    """Distance and time on each trail, if the hiker picked trails out of the hike."""
    parts = _parts_of(activity, session)
    if parts or activity.on_trail_m is not None:
        route = session.get(CanonicalRoute, activity.canonical_route_id)
        activity.on_trail_m, seconds = measure_on_trail(activity, route)
        if not activity.time_edited:
            activity.on_trail_s = seconds
    for part in parts:
        route = session.get(CanonicalRoute, part.canonical_route_id)
        part.distance, seconds = measure_on_trail(activity, route)
        if not part.time_edited:
            part.moving_time = seconds


def _stays_on_trail(activity: Activity, session: Session) -> bool:
    """
    Whether a hike keeps its trail whatever its new track says: the hiker picked the
    trail, or their rating of it would stop showing without this hike.
    """
    route_id = activity.canonical_route_id
    if (
        activity.on_trail_m is not None
        or _parts_of(activity, session)
        # What they wrote about the hike is about this trail
        or session.get(HikeReview, activity.id)
        # Kept for hikes that matching left to the hiker
        or session.get(SectionSuggestion, activity.id)
        or session.get(RouteProposal, activity.id)
    ):
        return True
    if session.get(UserRouteRating, (activity.user_id, route_id)):
        other_hike = session.exec(
            select(Activity.id).where(
                Activity.user_id == activity.user_id,
                Activity.canonical_route_id == route_id,
                Activity.is_ignored.is_(False),
                Activity.id != activity.id,
            )
        ).first()
        if not other_hike:
            return True
    match, _ = find_match(hike_line(activity), session)
    return not match or match[0].id != route_id


def replace_track(activity: Activity, track: GpxTrack, session: Session) -> None:
    """
    Gives a hike the track its recording has now, and commits. A trail that matching
    chose is chosen again. Nothing a hiker picked, ranked or named goes away.
    """
    # Waits for anyone putting the hike on a trail or answering its named route
    session.refresh(activity, with_for_update=True)
    stays = activity.canonical_route_id is not None and _stays_on_trail(
        activity, session
    )  # Looks at the track it had
    hikes = [activity, *_parts_of(activity, session)] if stays else []
    followed = [hike for hike in hikes if _follows(hike, activity, session)]

    activity.raw_polyline = from_shape(track.line, srid=4326)
    activity.track_breaks = track.breaks or None
    activity.track_times = track.times
    activity.distance = track.distance_m
    if not activity.time_edited:
        activity.moving_time = track.moving_time_s
        activity.elapsed_time = track.elapsed_time_s
    for hike in [activity, *_parts_of(activity, session)]:
        if hike.date_edited:
            hike.recorded_start = track.start
        else:
            hike.start_date = track.start

    if stays:
        for hike in hikes:
            if _follows(hike, activity, session):
                hike.is_off_trail = False
            elif hike in followed and _is_ranked(hike, session):
                hike.is_off_trail = True
        measure_again(activity, session)
        session.commit()
        return
    _match_again(activity, session)


def _match_again(activity: Activity, session: Session) -> None:
    """Forgets a hike's trail and looks for the one it is on, and commits."""
    activity.canonical_route_id = activity.match_confidence = None
    activity.on_trail_m = activity.on_trail_s = None
    activity.is_off_trail = False
    session.exec(
        delete(SectionSuggestion).where(SectionSuggestion.activity_id == activity.id)
    )
    proposal = session.get(RouteProposal, activity.id)
    if proposal:  # On a trail, the route they named would drop out of sight
        recheck(activity, proposal)
        session.commit()
    else:
        session.flush()
        match_activity_to_route(activity.id, session=session)


def off_trail_fields(activity: Activity, session: Session) -> Optional[dict]:
    """What the hiker is told about a hike that was trimmed off its trail."""
    if not activity.is_off_trail:
        return None
    route = session.get(CanonicalRoute, activity.canonical_route_id)
    return {
        "activity_id": activity.id,
        "trail": {"id": route.id, "name": route.name},
        "is_one_of_several": is_one_of_several(activity, session),
    }


def off_trail_hikes(activity: Activity, session: Session) -> list[dict]:
    """The same for each of the trails that a recording is on."""
    hikes = [activity, *_parts_of(activity, session)]
    found = [off_trail_fields(hike, session) for hike in hikes]
    return [fields for fields in found if fields]


def is_one_of_several(activity: Activity, session: Session) -> bool:
    """Whether the recording was put on more than one trail."""
    return bool(activity.part_of_id or _parts_of(activity, session))


def unrank(activity: Activity, user: User, session: Session) -> None:
    """
    Deletes the ranking that kept a hike on its trail, and commits. The trail is then
    chosen again, unless the hiker had picked several out of the recording.
    """
    delete_rating(user, activity.canonical_route_id, session)
    if is_one_of_several(activity, session):
        session.commit()
    else:
        _match_again(activity, session)
