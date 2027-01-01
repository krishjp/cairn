"""
Puts the pieces of one trail together that were saved as trails of their own: those that
go on where another ends, often spelled another way there ("Stewart", "Stewart Trail").
Imports do the same now. A short piece across a gap is hidden, as its trail is there.
"""

from collections import defaultdict
from collections.abc import Collection
from dataclasses import dataclass, field
from typing import Optional

import shapely
from geoalchemy2.shape import from_shape
from shapely.geometry import LineString
from sqlalchemy.orm.attributes import flag_modified
from sqlmodel import Session, delete, select

from app.models.models import (
    CanonicalRoute,
    OfficialTrail,
    TrailApproach,
    TrailEnd,
    TrailNotice,
    TrailPoint,
)
from app.services.approaches import join_way
from app.services.corrections import (
    REACH_M,
    SAME_FULL_HIKE_SHARE,
    Duplicate,
    Entry,
    _ends_with,
    _in_batches,
    _is_full_hike,
    _is_route,
    _shown,
    merge,
    numbered_aliases,
    why_not_merged,
)
from app.services.hiding import is_liked
from app.services.official import shares
from app.services.osm_lines import is_one_name, join_pieces
from app.services.sections import move_points
from app.services.trail_line import (
    METERS_PER_DEGREE,
    TrailLine,
    facing,
    geodesic_length,
)
from app.services.trail_names import have_same_name, name_key

# Shorter than this, and a piece across a gap says nothing that its trail doesn't
SHORT_PIECE_M = 800.0
MAX_AWAY_M = 300.0
# Of a trail at least this many times as long. Two alike are each as much the trail.
TIMES_AS_LONG = 2
# Named places move with the line. It is the same one, so they are on it
POINT_AWAY_M = 300.0
# As imports have it: further apart, two places can have one name
SAME_POINT_M = 500.0


@dataclass
class Piece:
    keep: Entry
    drop: Entry
    # The whole trail's line with this piece and those before it. None to only hide it
    line: Optional[LineString]
    away_m: float
    doubt: str = ""
    # Full hikes of it with their new lines, or None for those that go with it
    hikes: list[tuple[int, Optional[LineString]]] = field(default_factory=list)


def _metres_between(a: LineString, b: LineString) -> float:
    near, other = shapely.shortest_line(a, b).coords
    return geodesic_length([near, other]) if near != other else 0.0


def find_pieces(
    session: Session, busy: Collection[int] = (), also: Collection[int] = ()
) -> list[Piece]:
    """Not with those in `busy`. Somebody has looked at the pieces in `also`."""
    shown = [route for route in _shown(session) if route.id not in busy]
    by_name, hikes = defaultdict(list), defaultdict(list)
    for route in shown:
        key = name_key(route.map_name)
        if route.osm_id is not None:
            by_name[key].append(route)
        elif _is_full_hike(route):
            hikes[key].append(route)
    groups = [
        [*found, *hikes[key]]
        for key, found in by_name.items()
        if len(found) > 1 and any(not _is_route(route) for route in found)
    ]
    pieces: list[Piece] = []
    for group, lines in _in_batches(groups, session):
        mapped = [route for route in group if route.osm_id is not None]
        mapped.sort(key=lambda route: (-route.length_m, route.id))
        numbers = numbered_aliases([route.id for route in mapped], session)
        found = _join_up(mapped, lines, numbers)
        walks = [route for route in group if route.osm_id is None]
        # Each line has the pieces before it, so those after one in doubt wait too
        waits = set()
        for piece in found:
            is_approved = piece.drop.id in also
            piece.doubt = _doubt(piece, walks, lines, session, is_approved)
            if piece.keep.id in waits and not piece.doubt:
                piece.doubt = "another piece of that trail has to be decided first"
            if piece.doubt:
                waits.add(piece.keep.id)
        # Measured from the lines that trails will have, without those in doubt
        sure = [p for p in found if not p.doubt]
        taken = {id for p in found for id in (p.drop.id, p.keep.id)}
        gone = {p.drop.id for p in sure}
        whole = {**lines, **{p.keep.id: p.line for p in sure}}
        stay = [route for route in mapped if route.id not in gone]
        short = _short_ones(stay, taken, whole, numbers)
        for piece in short:
            is_approved = piece.drop.id in also
            piece.doubt = _doubt(piece, walks, lines, session, is_approved)
        found += short
        _plan_hikes(found, walks, lines, session)
        pieces += found
    return sorted(pieces, key=lambda p: p.keep.id)  # Keeps the order of each trail's


def _plan_hikes(
    found: list[Piece],
    walks: list[Entry],
    lines: dict[int, LineString],
    session: Session,
) -> None:
    """
    Full hikes go on to the new end of their trail. Those of a piece that don't start at
    an end of the whole trail go with it, and so do those that are the same walk now.
    """
    of_trail = defaultdict(list)
    for piece in found:
        if not piece.doubt:
            of_trail[piece.keep.id, piece.line is None].append(piece)
    for (keep_id, is_hidden), pieces in of_trail.items():
        ours = not is_hidden
        plans: dict[int, Optional[LineString]] = {}
        for hike in walks:
            is_ours = any(
                _is_hike_of(hike, piece.keep, lines) for piece in pieces if ours
            )
            if not is_ours and not any(
                _is_hike_of(hike, piece.drop, lines) for piece in pieces
            ):
                continue
            approach = session.get(TrailApproach, hike.id)
            whole = None
            if not is_hidden and approach and approach.status == "joined":
                whole = join_way(approach.ways[0]["line"], pieces[-1].line)
            if whole or not is_ours:
                plans[hike.id] = whole
        walked = [] if is_hidden else [pieces[-1].line]
        # Those of the trail that stays come first, which has the older name
        by_trail = sorted(
            plans, key=lambda id: not _ends_with(lines[id], lines[keep_id])
        )
        for id in by_trail:
            whole = plans[id]
            if whole and any(_is_same_walk(whole, other) for other in walked):
                plans[id] = None
            elif whole:
                walked.append(whole)
        pieces[-1].hikes = list(plans.items())


def _is_hike_of(hike: Entry, trail: Entry, lines: dict[int, LineString]) -> bool:
    return have_same_name(hike.map_name, trail.map_name) and _ends_with(
        lines[hike.id], lines[trail.id]
    )


def _is_same_walk(a: LineString, b: LineString) -> bool:
    return min(shares(a, b, REACH_M)) >= SAME_FULL_HIKE_SHARE


def _join_up(
    mapped: list[Entry], lines: dict[int, LineString], numbers: dict[int, list[str]]
) -> list[Piece]:
    """Those put together from paths. Imports give a mapped route its own line again."""
    left, found = [route for route in mapped if not _is_route(route)], []
    while left:
        keep = left.pop(0)
        line, i = lines[keep.id], 0
        names = [keep.map_name, *numbers[keep.id]]
        while i < len(left):
            other = left[i]
            whole = None
            if line.distance(lines[other.id]) * METERS_PER_DEGREE < MAX_AWAY_M:
                theirs = [other.map_name, *numbers[other.id]]
                if is_one_name([*names, *theirs]):
                    whole = join_pieces(
                        [c[:2] for c in line.coords],
                        [c[:2] for c in lines[other.id].coords],
                    )
            if whole:
                away = _metres_between(line, lines[other.id])
                line, i = facing(LineString(whole), lines[keep.id]), 0
                names += theirs
                found.append(Piece(keep, other, line, away))
                left.remove(other)
            else:
                i += 1
    return found


def _short_ones(
    mapped: list[Entry],
    taken: set[int],
    lines: dict[int, LineString],
    numbers: dict[int, list[str]],
) -> list[Piece]:
    """Each with the longest trail near it that it can be a piece of."""
    found, names = [], defaultdict(list, {k: list(v) for k, v in numbers.items()})
    for short in mapped:
        if short.length_m >= SHORT_PIECE_M or _is_route(short) or short.id in taken:
            continue
        for keep in mapped:
            if keep.length_m < TIMES_AS_LONG * short.length_m:
                break  # They are longest first
            if not have_same_name(short.map_name, keep.map_name):
                continue
            away = _metres_between(lines[short.id], lines[keep.id])
            if away > MAX_AWAY_M or any(p.drop.id == keep.id for p in found):
                continue
            theirs = [short.map_name, *numbers[short.id]]
            if is_one_name([*names[keep.id], *theirs]):
                names[keep.id] += theirs
                found.append(Piece(keep, short, None, away))
            break
    return found


def _doubt(
    piece: Piece,
    hikes: list[Entry],
    lines: dict[int, LineString],
    session: Session,
    is_approved: bool,
) -> str:
    """What only a person can decide. If `is_approved`, what nobody can for now."""
    both = (piece.keep, piece.drop) if piece.line else (piece.drop,)
    for entry in both:
        route = session.get(CanonicalRoute, entry.id)
        if route.way_back:
            return "its loop was closed by hand"
        if piece.line and entry is piece.keep and _has_places(route.id, session):
            return "places on it were chosen by an admin, or it has sections"
        if not is_approved and is_liked(route, session):
            return "people hiked, rated or saved it, or it is known elsewhere"
        for hike in hikes:
            if _is_hike_of(hike, entry, lines) and (
                is_liked(session.get(CanonicalRoute, hike.id), session)
                or _has_sections(hike.id, session)
            ):
                return f"people hiked, rated or saved {hike.name} (#{hike.id})"
    # A share of none: it is another stretch of the trail
    as_part = Duplicate(piece.keep, piece.drop, 0.0, 0.0, "a piece of it")
    return why_not_merged(as_part, session, is_approved) or ""


def _has_sections(route_id: int, session: Session) -> bool:
    parts = select(CanonicalRoute.id).where(CanonicalRoute.parent_id == route_id)
    return session.exec(parts.limit(1)).first() is not None


def _has_places(route_id: int, session: Session) -> bool:
    """Whether anything is measured along a trail's line, or somebody chose a part."""
    return any(
        session.exec(query.limit(1)).first() is not None
        for query in (
            select(CanonicalRoute.id).where(CanonicalRoute.parent_id == route_id),
            select(TrailNotice.route_id).where(TrailNotice.route_id == route_id),
            select(OfficialTrail.id).where(
                OfficialTrail.route_id == route_id, OfficialTrail.status == "used"
            ),
            select(TrailEnd.route_id).where(
                TrailEnd.route_id == route_id, TrailEnd.status == "ended"
            ),
            select(TrailApproach.route_id).where(
                TrailApproach.route_id == route_id, TrailApproach.status == "joined"
            ),
        )
    )


def join(piece: Piece, session: Session) -> None:
    """Puts a piece into its trail and hides it. The caller commits."""
    found = Duplicate(piece.keep, piece.drop, 0.0, 0.0, "a piece of it")
    merge(found, session)
    for id, line in piece.hikes:
        hike = session.get(CanonicalRoute, id)
        if line is None:
            hike.is_inactive = True
            continue
        whole = TrailLine.of(line)
        move_points(hike, TrailLine.of(hike.geometry), whole, POINT_AWAY_M, session)
        hike.geometry, hike.length_m = from_shape(line, srid=4326), whole.length
        hike.sac_scale = None  # Until add_sac_scale looks it up again
    if piece.line is None:
        return
    keep = session.get(CanonicalRoute, piece.keep.id)
    drop = session.get(CanonicalRoute, piece.drop.id)
    new = TrailLine.of(piece.line)
    for route in (keep, drop):
        move_points(route, TrailLine.of(route.geometry), new, POINT_AWAY_M, session)
    places = session.exec(
        select(TrailPoint).where(TrailPoint.route_id == keep.id)
    ).all()
    for point in session.exec(
        select(TrailPoint).where(TrailPoint.route_id == drop.id)
    ).all():
        if any(
            (place.name, place.kind) == (point.name, point.kind)
            and abs(place.distance_m - point.distance_m) < SAME_POINT_M
            for place in places
        ):
            session.delete(point)
        else:
            point.route_id = keep.id
    for model in (TrailApproach, TrailEnd, OfficialTrail):
        session.exec(
            delete(model).where(model.route_id == keep.id, model.status == "pending")
        )
    keep.geometry, keep.length_m = from_shape(piece.line, srid=4326), new.length
    if keep.sac_scale is not None or drop.sac_scale is not None:
        ours, more = keep.sac_scale or {}, drop.sac_scale or {}
        keep.sac_scale = {
            grade: ours.get(grade, 0) + more.get(grade, 0) for grade in {**ours, **more}
        }
        flag_modified(keep, "sac_scale")
    # Imports know the whole trail by its lowest path
    old, lowest = keep.osm_id, -min(abs(keep.osm_id), abs(drop.osm_id))
    if old != lowest:
        drop.osm_id = None
        session.flush()
        keep.osm_id = lowest
        session.flush()
        drop.osm_id = old
    session.flush()
