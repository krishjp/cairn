"""
Compares our trails with the government's, from the USGS National Digital Trails data,
which is in the public domain and includes the National Park Service's own lines.

Neither is always right, so an admin decides which line to use where they differ, and
whether to add trails that we don't have.
"""

import logging
import re
from collections import defaultdict
from datetime import datetime
from typing import Any, Dict, Iterable, List, Optional

import numpy as np
import requests
import shapely
from geoalchemy2.shape import from_shape, to_shape
from shapely.geometry import LineString
from sqlmodel import Session, delete, func, or_, select

from app.core.config import settings
from app.models.models import (
    CanonicalRoute,
    OfficialTrail,
    SectionSuggestion,
    TrailApproach,
)
from app.services.approaches import (
    MAX_LINE_POINTS,
    MAX_SECTION_MOVE_M,
    ApproachError,
    PathNetwork,
    join_way,
)
from app.services.ends import chosen_end, end_line
from app.services.osm_lines import MAX_GAP_M, Line, join_ways, main_ways, named_trails
from app.services.sections import move_points, move_sections
from app.services.trail_names import have_same_name, same_name
from app.services.trail_rules import is_vehicle_name
from app.services.trail_line import (
    METERS_PER_DEGREE,
    SAME_PATH_M,
    TrailLine,
    geodesic_length,
    in_metres,
    metres_per_degree,
)

logger = logging.getLogger(__name__)

# The trails layer of The National Map
TRAILS_URL = (
    "https://carto.nationalmap.gov/arcgis/rest/services/transportation/MapServer/37"
    "/query"
)
PAGE_SIZE = 1000
MAX_PAGES = 50
# Trails with the same name this far apart are different ones
SAME_TRAIL_M = 200.0
# Differences smaller than either of these aren't worth asking about
MIN_DIFFERENCE_M = 300.0
MIN_DIFFERENCE_SHARE = 0.1
# A trail is new if we have less than this much of it, under any name
MAX_KNOWN_SHARE = 0.5
# Two official lines are of one trail if this much of the shorter is along the longer
MIN_SAME_SHARE = 0.5
# How far past an area trails are fetched too, so those at its edge are complete
EDGE_DEGREES = 0.03
# Names that say what a path is, not which one, and town paths
PLAIN_NAME = re.compile(
    r".*(sidewalk|pathways?|footpath|boardwalk|paved path)|"
    r"((unnamed|bike|foot|paved|access|stock|the|trails?|paths?|pathways?|footpath|"
    r"sidewalk|bridge|boardwalk|road|connector|spur)\W*)+"
)


def fetch_official_trails(bbox: str) -> Optional[List[Dict[str, Any]]]:
    """The government's trails that have a name in a bounding box. None if that failed."""
    south, west, north, east = (float(value) for value in bbox.split(","))
    query = {
        "f": "geojson",
        "where": "name IS NOT NULL AND trailtype = 'Terra Trail'",
        "geometry": f"{west - EDGE_DEGREES},{south - EDGE_DEGREES},"
        f"{east + EDGE_DEGREES},{north + EDGE_DEGREES}",
        "geometryType": "esriGeometryEnvelope",
        "inSR": 4326,
        "outSR": 4326,
        "outFields": "name,sourceoriginator,hikerpedestrian",
        "orderByFields": "objectid",
        "resultRecordCount": PAGE_SIZE,
    }
    found = []
    for _ in range(MAX_PAGES):
        try:
            response = requests.get(
                TRAILS_URL,
                params={**query, "resultOffset": len(found)},
                headers={"User-Agent": "Ometto-Project/1.0"},
                timeout=60,
            )
            response.raise_for_status()
            page = response.json()["features"]  # Errors come without any
        except Exception as e:
            logger.error(f"Error fetching from The National Map: {e}")
            return None
        found += page
        if len(page) < PAGE_SIZE:
            return found
    logger.error("The National Map has too many trails here. Import a smaller area.")
    return None


def join_official(features: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """
    The official trails, each put together from its pieces. Where agencies map the same
    ground, one of them is used, so the trail doesn't go out on one map and back on the
    other.
    """
    pieces, source_of, for_hikers = [], {}, set()
    for feature in features:
        about, shape = feature["properties"], feature["geometry"]
        name = (about.get("name") or "").strip()
        if (
            not shape
            or not name
            or PLAIN_NAME.fullmatch(name.casefold())
            or (about.get("hikerpedestrian") or "Yes")[0] != "Y"
        ):
            continue
        lines = shape["coordinates"]
        for line in [lines] if shape["type"] == "LineString" else lines:
            id = len(pieces) + 1
            source_of[id] = about.get("sourceoriginator") or "USGS"
            if about.get("hikerpedestrian"):
                for_hikers.add(id)
            points = [{"lon": round(p[0], 6), "lat": round(p[1], 6)} for p in line]
            pieces.append({"id": id, "tags": {"name": name}, "geometry": points})
    trails = []
    for trail in named_trails(pieces, []):
        by_source = defaultdict(list)
        for member in trail["members"]:
            by_source[source_of[member["ref"]]].append(member)
        # The agency with most of the trail first, and what only others have after it
        maps = {
            source: main_ways({"members": members})
            for source, members in by_source.items()
        }
        sources = sorted(maps, key=lambda s: -sum(map(geodesic_length, maps[s])))
        ways = maps[sources[0]]
        is_hike = any(member["ref"] in for_hikers for member in trail["members"])
        for source in sources[1:]:
            ways = ways + _only_on(maps[source], ways)
        trails.append(
            {
                "name": trail["tags"]["name"],
                "source": sources[0],
                "line": LineString(join_ways(ways)),
                "is_hike": is_hike,
            }
        )
    return trails


def _only_on(ways: List[Line], others: List[Line]) -> List[Line]:
    """The parts of one agency's ways that go somewhere another agency's don't."""
    scale = metres_per_degree(others[0][0][1])
    lines = [LineString(np.asarray(way) * scale) for way in others]
    same_path = shapely.union_all([line.buffer(SAME_PATH_M) for line in lines])
    nearby = shapely.union_all([line.buffer(MAX_GAP_M) for line in lines])
    found = []
    for way in ways:
        line = LineString(np.asarray(way) * scale)
        if line.within(nearby):  # Another drawing of the same path
            continue
        if line.intersection(same_path).length <= MAX_GAP_M:  # They only meet
            found.append(way)
            continue
        parts = shapely.get_parts(line.difference(same_path))
        found += [
            [tuple(point) for point in np.round(shapely.get_coordinates(p) / scale, 6)]
            for p in parts
            if not p.within(nearby)
        ]
    return found


def measures_differently(ours: LineString, official: LineString) -> bool:
    """
    Whether the lines cover the same ground, but one is clearly longer. Not if ours only
    goes a little further, since agencies often name less of a trail.
    """
    latitude = official.coords[0][1]
    a, b = in_metres(ours, latitude), in_metres(official, latitude)
    only_ours = a.difference(b.buffer(SAME_PATH_M)).length
    only_official = b.difference(_around(a, b)).length
    enough = _enough_m(ours, official)
    if max(only_ours, only_official) >= enough:
        return False
    longer_m = TrailLine.of(ours).length - TrailLine.of(official).length
    return longer_m - only_ours >= enough or -longer_m >= enough


def _enough_m(ours: LineString, official: LineString) -> float:
    """How large a difference between these is worth asking about."""
    longest = max(TrailLine.of(ours).length, TrailLine.of(official).length)
    return max(MIN_DIFFERENCE_M, MIN_DIFFERENCE_SHARE * longest)


def shares(a: LineString, b: LineString, reach_m: float) -> list[float]:
    """The share of each line that is this close to the other."""
    latitude = b.coords[0][1]
    a, b = in_metres(a, latitude), in_metres(b, latitude)
    return [
        one.intersection(other.buffer(reach_m)).length / one.length
        for one, other in ((a, b), (b, a))
    ]


def overlap(a: LineString, b: LineString, reach_m: float) -> float:
    """The share of each line that is this close to the other, whichever is less."""
    return min(shares(a, b, reach_m))


def _is_near(a: LineString, b: LineString) -> bool:
    latitude = b.coords[0][1]
    return in_metres(a, latitude).dwithin(in_metres(b, latitude), SAME_TRAIL_M)


def _around(ours: LineString, official: shapely.Geometry) -> shapely.Geometry:
    """
    The ground along our line, in metres. Only near the official one, since ours can go
    on for hundreds of miles.
    """
    if official.is_empty:
        return shapely.Polygon()
    margin = 2 * SAME_PATH_M
    west, south, east, north = official.bounds
    box = west - margin, south - margin, east + margin, north + margin
    return shapely.clip_by_rect(ours, *box).buffer(SAME_PATH_M)


def _missing_m(
    line: LineString,
    session: Session,
    ours: Optional[Dict[int, LineString]] = None,
    left_out: Iterable[LineString] = (),
) -> float:
    """
    How much of a line is on none of our trails, whatever they are called, nor `left_out`.
    `ours` has lines to use for some of our trails instead of the saved ones.
    """
    ours = ours or {}
    bounds = shapely.box(*line.bounds).buffer(SAME_PATH_M / METERS_PER_DEGREE * 2)
    routes = session.exec(
        select(CanonicalRoute).where(
            CanonicalRoute.parent_id.is_(None),
            CanonicalRoute.id.not_in(ours),
            # Only compares bounds: exact distances to very long trails are slow
            CanonicalRoute.geometry.intersects(from_shape(bounds, 4326)),
        )
    ).all()
    latitude = line.coords[0][1]
    left = in_metres(line, latitude)
    for our_line in [
        *ours.values(),
        *(to_shape(r.geometry) for r in routes),
        *left_out,
    ]:
        left = left.difference(_around(in_metres(our_line, latitude), left))
    return left.length


def compare_official(
    features: List[Dict[str, Any]],
    ours: Dict[int, tuple[str, LineString]],
    bbox: str,
    session: Session,
    network: Optional[PathNetwork] = None,
    closed: Iterable[LineString] = (),
    roads: Iterable[LineString] = (),
) -> None:
    """
    Asks an admin about official trails that differ from ours or are missing, unless one
    has decided already. `ours` has the name and line of each trail just imported, as OSM
    has it but with the way to its start. With a `network`, trails we don't have start
    where people can reach them. The ground of `closed` trails isn't asked about,
    nor that of vehicle `roads` unless the agency says a trail there is for hikers.
    """
    south, west, north, east = (float(value) for value in bbox.split(","))
    area = shapely.box(west, south, east, north)
    whole_area = area.buffer(EDGE_DEGREES)
    trails = [t for t in join_official(features) if t["line"].intersects(area)]
    trails.sort(key=lambda t: -t["line"].length)
    found = [
        _compare(trail, ours, whole_area, session, closed, roads) for trail in trails
    ]

    # That takes a while, and an admin can answer meanwhile. So the questions are only
    # read now, and locked until they are saved.
    rows = session.exec(
        select(OfficialTrail)
        .order_by(OfficialTrail.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).all()
    done = {row.route_id for row in rows if row.status != "pending"}
    saved, stale = _saved_rows(trails, rows)
    asked = set()
    for i, (trail, (route_id, is_wanted)) in enumerate(zip(trails, found)):
        if route_id and route_id in done:  # Answered, or asked about another part of it
            continue
        row = next((r for r in rows if route_id and r.route_id == route_id), None)
        if row:  # A trail has one row at most
            stale.add(row.id)
        else:
            row = saved.get(i)
        if row and row.status != "pending":
            continue
        if is_wanted:
            line = trail["line"]
            if not route_id and network and network.starts_at_wrong_end(line):
                trail["line"] = line.reverse()
            if not row or row.id in asked:
                row = OfficialTrail()
            row.route_id, row.name = route_id, trail["name"]
            row.source = trail["source"]
            row.length_m = TrailLine.of(trail["line"]).length
            row.line = [list(point) for point in trail["line"].coords]
            session.add(row)
            session.flush()
            asked.add(row.id)
            done.add(route_id)
    # The maps agree now, or another row asks about the same trail
    for row in rows:
        if row.id in stale - asked and row.status == "pending":
            session.delete(row)
    session.commit()


def _compare(
    trail: Dict[str, Any],
    ours: Dict[int, tuple[str, LineString]],
    whole_area: shapely.Polygon,
    session: Session,
    closed: Iterable[LineString],
    roads: Iterable[LineString],
) -> tuple[Optional[int], bool]:
    """The trail of ours that an official one is, if any, and whether to ask about it."""
    name, line = trail["name"], trail["line"]
    same = {
        id: our_line
        for id, (our_name, our_line) in ours.items()
        if have_same_name(our_name, name) and _is_near(our_line, line)
    }
    # Along a road we left out, only if the agency says it's for hikers
    left_out = closed if trail["is_hike"] else [*closed, *roads]
    missing_m = _missing_m(line, session, same, left_out)
    if not same:
        length_m = in_metres(line, line.coords[0][1]).length
        is_road = not trail["is_hike"] and is_vehicle_name(trail["name"])
        return None, not is_road and missing_m > MAX_KNOWN_SHARE * length_m
    # Trails nearby can share a name, so the one it has the most ground in common with
    route_id = max(same, key=lambda id: (_shared_m(same[id], line), same[id].length))
    our_line = same[route_id]
    # Past the edge of the import, either could be incomplete
    is_whole = whole_area.contains(shapely.union(our_line, line))
    is_wanted = is_whole and (
        missing_m >= _enough_m(our_line, line) or measures_differently(our_line, line)
    )
    return route_id, is_wanted


def _shared_m(ours: LineString, official: LineString) -> float:
    latitude = official.coords[0][1]
    official = in_metres(official, latitude)
    return official.intersection(_around(in_metres(ours, latitude), official)).length


def _saved_rows(
    trails: List[Dict[str, Any]], rows: List[OfficialTrail]
) -> tuple[Dict[int, OfficialTrail], set[int]]:
    """
    The row each official trail has from an earlier import, by its place in `trails`,
    and the ids of all rows about them. Different trails nearby can share a name, so
    each gets the row whose line is most like its own.
    """
    named, pairs = defaultdict(list), []
    for j, row in enumerate(rows):
        named[same_name(row.name)].append((j, row, LineString(row.line)))
    for i, trail in enumerate(trails):
        line = trail["line"]
        for j, row, its_line in named[same_name(trail["name"])]:
            if _is_near(its_line, line):
                share = round(max(shares(its_line, line, SAME_PATH_M)), 2)
                pairs.append((-share, row.status == "pending", j, i))
    saved, taken, about = {}, set(), set()
    for share, is_pending, j, i in sorted(pairs):
        is_same = -share >= MIN_SAME_SHARE
        # An answer also counts for the pieces of a trail that was split since
        if i not in saved and (j not in taken or is_same and not is_pending):
            saved[i] = rows[j]
            taken.add(j)
        if is_same or j in taken:
            about.add(rows[j].id)
    return saved, about


def used_line(route: Optional[CanonicalRoute], session: Session):
    """The official line an admin chose for a trail, if any."""
    row = (
        route
        and session.exec(
            select(OfficialTrail).where(
                OfficialTrail.route_id == route.id, OfficialTrail.status == "used"
            )
        ).first()
    )
    return LineString(row.line) if row else None


def added_before(
    name: str, line: LineString, session: Session
) -> Optional[CanonicalRoute]:
    """A trail added from an official map that OpenStreetMap has now as well."""
    rows = session.exec(
        select(OfficialTrail, CanonicalRoute)
        .join(CanonicalRoute, CanonicalRoute.id == OfficialTrail.route_id)
        .where(OfficialTrail.status == "used", CanonicalRoute.osm_id.is_(None))
    ).all()
    for row, route in rows:
        names = {same_name(n) for n in (row.name, route.name, route.map_name) if n}
        if same_name(name) in names and _is_near(LineString(row.line), line):
            return route
    return None


def _with_way(route: CanonicalRoute, line: LineString, session: Session):
    """
    An official line in our trail's direction, with the way to its start if we added one
    and the line doesn't have it, and only up to where we ended the trail.
    """
    approach = session.get(TrailApproach, route.id)
    if approach and approach.status == "joined":
        return join_way(approach.ways[0]["line"], line)
    if end := chosen_end(route, session):
        return end_line(line, end.starts[0]["at"], end.at)
    start = to_shape(route.geometry).coords[0]
    ends = [geodesic_length([start, line.coords[i]]) for i in (0, -1)]
    return line if ends[0] <= ends[1] else line.reverse()


def _waiting(columns, name: str = ""):
    """Where a trail starts is asked first, since that changes its line."""
    asks_start = select(TrailApproach.route_id).where(TrailApproach.status == "pending")
    query = select(*columns).where(
        OfficialTrail.status == "pending",
        or_(
            OfficialTrail.route_id.is_(None), OfficialTrail.route_id.not_in(asks_start)
        ),
    )
    if name:  # Theirs, or what we call the trail it is compared with
        ours = select(CanonicalRoute.id).where(
            CanonicalRoute.name.icontains(name, autoescape=True)
        )
        query = query.where(
            or_(
                OfficialTrail.name.icontains(name, autoescape=True),
                OfficialTrail.route_id.in_(ours),
            )
        )
    return query


def _drawn(line: LineString) -> dict:
    trail = TrailLine.of(line)
    return {"length_m": trail.length, "line": trail.simplified(MAX_LINE_POINTS)}


def waiting_official(limit: int, session: Session, name: str = "") -> dict:
    """Trails that differ from ours, then missing ones, and how many there are."""
    rows = session.exec(
        _waiting((OfficialTrail,), name)
        .order_by(OfficialTrail.route_id.is_(None), OfficialTrail.length_m.desc())
        .limit(limit)
    ).all()
    items = []
    for row in rows:
        line, ours = LineString(row.line), None
        if row.route_id:
            route = session.get(CanonicalRoute, row.route_id)
            line = _with_way(route, line, session) or line
            ours = {"name": route.name, **_drawn(to_shape(route.geometry))}
        items.append(
            {
                "id": row.id,
                "name": row.name,
                "source": row.source,
                "ours": ours,
                **_drawn(line),
            }
        )
    total = session.exec(_waiting((func.count(OfficialTrail.id),), name)).one()
    return {"total": total, "items": items}


def _lock_pending(id: int, session: Session) -> OfficialTrail:
    row = session.exec(
        select(OfficialTrail)
        .where(OfficialTrail.id == id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).first()
    if not row:
        raise ApproachError("This trail isn't waiting for an answer.", 404)
    if row.status != "pending":
        raise ApproachError("This trail was already answered.")
    return row


def _decide(row: OfficialTrail, status: str, session: Session) -> None:
    row.status, row.decided_at = status, datetime.utcnow()
    session.commit()


def skip_official(id: int, session: Session) -> None:
    """Keeps ours, or leaves the trail out. Later imports don't ask again."""
    _decide(_lock_pending(id, session), "skipped", session)


def use_official(id: int, name: Optional[str], session: Session) -> int:
    """
    Gives our trail the official line, or adds the trail under this name. Returns the
    trail's id. Its hikes and ratings stay, and later imports keep the line.
    """
    row = _lock_pending(id, session)
    line = LineString(row.line)
    if row.route_id is None:
        route = CanonicalRoute(
            name=name or row.name,
            geometry=from_shape(line, srid=4326),
            length_m=row.length_m,
            rating_mu=5.0,
            rating_sigma=settings.RANKING_INITIAL_SIGMA,
            rating_score=5.0,
        )
        session.add(route)
        session.flush()
        row.route_id = route.id
    else:
        route = session.exec(
            select(CanonicalRoute)
            .where(CanonicalRoute.id == row.route_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        ).one()
        old = TrailLine.of(route.geometry)
        whole = _with_way(route, line, session)
        if whole is None:
            raise ApproachError("The official line doesn't reach this trail's start.")
        new = TrailLine.of(whole)
        if not move_sections(route, new, MAX_SECTION_MOVE_M, session):
            raise ApproachError(
                "This trail has sections that the official line doesn't pass."
            )
        move_points(route, old, new, MAX_SECTION_MOVE_M, session)
        route.geometry = from_shape(whole, srid=4326)
        route.length_m = new.length
        if whole.coords[-1] != line.coords[-1]:
            row.line = row.line[::-1]
    route_id = route.id
    _decide(row, "used", session)
    # Hikes that matched nothing get checked against it. After the commit, since an
    # upload that holds one can be waiting for the trail.
    session.exec(delete(SectionSuggestion))
    session.commit()
    return route_id
