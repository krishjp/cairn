"""A recording from the phone that arrives again, perhaps trimmed since."""

from geoalchemy2.shape import from_shape, to_shape
from sqlmodel import Session, delete, select

from app.models.models import (
    Activity,
    CanonicalRoute,
    RouteProposal,
    SectionSuggestion,
    UserRouteRating,
)
from app.services.gpx import GpxTrack
from app.services.matching import (
    find_match,
    hike_line,
    match_activity_to_route,
    measure_on_trail,
)
from app.services.proposals import recheck


def is_same_track(activity: Activity, track: GpxTrack) -> bool:
    return (
        activity.start_date == track.start
        and activity.distance == track.distance_m
        and activity.moving_time == track.moving_time_s
        and (activity.track_breaks or []) == track.breaks
        and has_same_line(activity, track)
    )


def has_same_line(activity: Activity, track: GpxTrack) -> bool:
    return to_shape(activity.raw_polyline).coords[:] == track.line.coords[:]


def _parts_of(activity: Activity, session: Session) -> list[Activity]:
    return session.exec(
        select(Activity).where(Activity.part_of_id == activity.id)
    ).all()


def measure_again(activity: Activity, session: Session) -> None:
    """Distance and time on each trail, if the hiker picked trails out of the hike."""
    parts = _parts_of(activity, session)
    if parts or activity.on_trail_m is not None:
        route = session.get(CanonicalRoute, activity.canonical_route_id)
        activity.on_trail_m, activity.on_trail_s = measure_on_trail(activity, route)
    for part in parts:
        route = session.get(CanonicalRoute, part.canonical_route_id)
        part.distance, part.moving_time = measure_on_trail(activity, route)


def _stays_on_trail(activity: Activity, session: Session) -> bool:
    """
    Whether a hike keeps its trail whatever its new track says: the hiker picked the
    trail, or their rating of it would stop showing without this hike.
    """
    route_id = activity.canonical_route_id
    if (
        activity.on_trail_m is not None
        or _parts_of(activity, session)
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

    activity.raw_polyline = from_shape(track.line, srid=4326)
    activity.track_breaks = track.breaks or None
    activity.track_times = track.times
    activity.distance = track.distance_m
    activity.moving_time = track.moving_time_s
    activity.start_date = track.start
    for part in _parts_of(activity, session):
        part.start_date = track.start

    if stays:
        measure_again(activity, session)
        session.commit()
        return
    activity.canonical_route_id = activity.match_confidence = None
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
