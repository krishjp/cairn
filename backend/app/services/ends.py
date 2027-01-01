"""
Finds trails that go on past the place they are named after, and ends them there.

OpenStreetMap's "Gem Lake Trail" passes Gem Lake and goes on for miles, but the hike
people mean by that name turns round at the lake. Others are hiked to their end, which
looks the same on a map. So an admin decides.
"""

from datetime import datetime
from typing import Any, Dict, List, Optional

from geoalchemy2.shape import from_shape, to_shape
from shapely.geometry import LineString
from sqlmodel import Session, delete, func, select

from app.models.models import (
    CanonicalRoute,
    SectionSuggestion,
    TrailApproach,
    TrailEnd,
    TrailPoint,
)
from app.services.approaches import (
    MAX_LINE_POINTS,
    MAX_MOVE_M,
    MAX_SECTION_MOVE_M,
    ApproachError,
    PathNetwork,
)
from app.services.renaming import rename
from app.services.sections import MIN_SECTION_M, covers_whole, move_sections
from app.services.trail_line import TrailLine, geodesic_length
from app.services.trail_names import same_name
from app.services.turning import turn_round

# Where people turn round. They also walk to passes and falls, but trails go through a
# pass by nature, and past most falls.
KINDS = {"peak", "water"}
# How far a trail may be from the top, or from the middle of the lake
PLACE_REACH_M = 300.0
# A trail has to go on for this far and this share of its length to be asked about
MIN_PAST_M = 500.0
MIN_PAST_SHARE = 0.15


def place_on(
    name: str, line: LineString, context: List[Dict[str, Any]]
) -> Optional[tuple[str, tuple[float, float]]]:
    """
    The peak or lake a trail is named after, and where the trail passes it, if it goes
    on for a while on both sides.
    """
    trail = TrailLine.of(line, name=name)
    if not trail.is_one_way:
        return None
    found = []
    for element in context:
        tags, at = element.get("tags", {}), element.get("center", element)
        if (
            tags.get("natural") in KINDS
            and "lat" in at
            and same_name(tags.get("name", "")) == same_name(name)
        ):
            along, away = trail.locate(at["lon"], at["lat"])
            found.append((away, along, tags["name"].strip()))
    if not found:
        return None
    away, along, place = min(found)
    past_m = min(along, trail.length - along)
    enough = max(MIN_PAST_M, MIN_PAST_SHARE * trail.length)
    if away > PLACE_REACH_M or past_m < enough:
        return None
    return place, trail.point_at(along)


def end_line(line: LineString, start, at) -> Optional[LineString]:
    """
    The part of a line from its end at `start` to `at`, or None if it doesn't have
    these any more.
    """
    ends = [geodesic_length([line.coords[i][:2], start]) for i in (0, -1)]
    trail = TrailLine.of(line if ends[0] <= ends[1] else line.reverse())
    along, away = trail.locate(*at)
    if max(min(ends), away) > MAX_MOVE_M or along < MIN_SECTION_M:
        return None
    return trail.slice(0.0, along)


def chosen_end(route: Optional[CanonicalRoute], session: Session) -> Optional[TrailEnd]:
    """Where an admin ended a trail, if one did."""
    # Read again, since an admin may have answered during an import
    end = route and session.get(TrailEnd, route.id, populate_existing=True)
    return end if end and end.status == "ended" else None


def suggest_end(
    route: CanonicalRoute,
    line: LineString,
    context: List[Dict[str, Any]],
    network: PathNetwork,
    session: Session,
) -> None:
    """
    Asks an admin about a trail that goes on past the place it is named after, unless
    one has decided already. `line` is the trail as it is in OSM. Only asked where people
    can start at one of its ends: others are links between trails, and what they miss is
    the way there.
    """
    known = session.get(TrailEnd, route.id)
    if known and known.status != "pending":
        return
    found = None
    if not session.get(TrailApproach, route.id):
        found = place_on(route.name, line, context)
    starts = []
    if found:
        starts = network.starts_of(line)
    if starts:
        place, at = found
        known = known or TrailEnd(route_id=route.id, place=place, at=[], starts=[])
        known.place, known.at, known.starts = place, list(at), starts
        session.add(known)
    elif known:
        session.delete(known)


def waiting_ends(limit: int, session: Session, name: str = "") -> dict:
    """Trails that wait for an answer, longest first, and how many there are."""
    waiting = [TrailEnd.status == "pending"]
    if name:
        named = select(CanonicalRoute.id).where(
            CanonicalRoute.name.icontains(name, autoescape=True)
        )
        waiting.append(TrailEnd.route_id.in_(named))
    found = session.exec(
        select(TrailEnd, CanonicalRoute)
        .join(CanonicalRoute, CanonicalRoute.id == TrailEnd.route_id)
        .where(*waiting)
        .order_by(CanonicalRoute.length_m.desc(), TrailEnd.route_id)
        .limit(limit)
    ).all()
    items = []
    for end, route in found:
        line = to_shape(route.geometry)
        starts = []
        for start in end.starts:
            part = end_line(line, start["at"], end.at)
            if part:
                starts.append({**start, **_drawn(part)})
        items.append(
            {
                "route_id": route.id,
                "name": route.name,
                "place": end.place,
                **_drawn(line),
                "starts": starts,
            }
        )
    total = session.exec(select(func.count(TrailEnd.route_id)).where(*waiting)).one()
    return {"total": total, "items": items}


def _drawn(line: LineString) -> dict:
    trail = TrailLine.of(line)
    return {"length_m": trail.length, "line": trail.simplified(MAX_LINE_POINTS)}


def _lock_pending(route_id: int, session: Session) -> tuple[TrailEnd, CanonicalRoute]:
    """A waiting trail and its question. The trail is locked first, as in an import."""
    route = session.exec(
        select(CanonicalRoute)
        .where(CanonicalRoute.id == route_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).first()
    end = session.get(TrailEnd, route_id, populate_existing=True)
    if not end:
        raise ApproachError("This trail isn't waiting for an answer.", 404)
    if end.status != "pending":
        raise ApproachError("This trail was already answered.")
    return end, route


def keep_whole(route_id: int, session: Session, name: Optional[str] = None) -> None:
    """People hike all of it. Later imports don't ask again."""
    end, route = _lock_pending(route_id, session)
    rename(route, name, session)
    end.status, end.decided_at = "kept", datetime.utcnow()
    session.commit()


def _fit_sections(
    route: CanonicalRoute, line: LineString, place: str, session: Session
) -> None:
    """
    Turns the trail round if the shorter line starts at its far end, and moves its
    sections onto that line. Refuses if one doesn't fit there.
    """
    first = to_shape(route.geometry).coords[0][:2]
    if first != line.coords[0][:2] and not turn_round(route, session):
        raise ApproachError(
            "This trail can't be turned round: a section's name or a notice has a mile "
            "marker."
        )
    new = TrailLine.of(line)
    if not move_sections(route, new, MAX_SECTION_MOVE_M, session):
        raise ApproachError(f"This trail has sections that go on past {place}.")
    sections = select(CanonicalRoute).where(CanonicalRoute.parent_id == route.id)
    for section in session.exec(sections).all():
        if covers_whole(section.start_m, section.end_m, new.length):
            raise ApproachError(
                f"This trail already has a section for that: {section.name}."
            )


def end_at_place(
    route_id: int,
    at: tuple[float, float],
    session: Session,
    name: Optional[str] = None,
) -> float:
    """
    Makes the trail go from the end at `at` to the place it is named after, and returns
    its new length. Its hikes and ratings stay, and later imports end it there too.
    """
    end, route = _lock_pending(route_id, session)
    start = next((s for s in end.starts if tuple(s["at"]) == at), None)
    if not start:  # Imported again since the admin's page was loaded
        raise ApproachError("The trail has changed. Please pick again.")
    line = end_line(to_shape(route.geometry), at, end.at)
    if line is None:
        raise ApproachError("The trail has moved. Please import it again.")
    with session.begin_nested():  # A refusal undoes what was done until then
        _fit_sections(route, line, end.place, session)
    new = TrailLine.of(line)
    points = select(TrailPoint).where(TrailPoint.route_id == route_id)
    for point in session.exec(points).all():
        if point.distance_m > new.length + 1:
            session.delete(point)
    route.geometry = from_shape(line, srid=4326)
    route.length_m = new.length
    rename(route, name, session)
    end.status, end.starts, end.decided_at = "ended", [start], datetime.utcnow()
    session.commit()
    # Suggested parts can be past the end. Hikes on them get checked again. After the
    # commit, since an upload that holds one can be waiting for the trail.
    session.exec(delete(SectionSuggestion))
    session.commit()
    return new.length
