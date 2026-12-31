"""
Closes loops that have a gap on the map. A trail called "Pond Loop" is put together from
the paths with that name, so where it shares a stretch with another trail or a path
without a name, it ends there and looks like an out and back.

The way back is only added where nobody has to guess: it is short next to the trail, the
only one, and not along a road. It is kept with the trail, so that imports add it again.
"""

import heapq
import logging
import math
import re
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

import shapely
from geoalchemy2.shape import from_shape, to_shape
from shapely.geometry import LineString, box
from sqlmodel import Session, func, select

from app.models.models import CanonicalRoute, TrailApproach, TrailEnd
from app.services.approaches import with_way_back
from app.services.gap_fill import FOOTPATHS, ROADS
from app.services.osm import osm_element_to_line
from app.services.osm_files import MapFileError, find_map, hiking_routes, ways_within
from app.services.trail_line import (
    TrailLine,
    geodesic_length,
    in_metres,
    metres_per_degree,
)
from app.services.trail_rules import (
    have_same_name,
    is_inactive,
    is_inactive_way,
    is_vehicle_name,
    why_left_out,
)

logger = logging.getLogger(__name__)

LOOP = re.compile(r"\bloop\b", re.IGNORECASE)
# "Pond Loop Connector" isn't the loop, and "Peak via Pond Loop" only goes along it
NOT_THE_LOOP = re.compile(
    r" via |\b(access|spur|connector|link|cutoff)\b", re.IGNORECASE
)
# A longer way back is a guess at another hike
MAX_BACK_SHARE = 0.5
# This much of the way back can be on roads people drive on
MAX_ROAD_SHARE = 0.2
# Another way back is as good if it isn't longer than this, and mostly a different one
AS_GOOD = 1.25
DIFFERENT_SHARE = 0.3
# How far a trail's end can be from the path it is on
SNAP_M = 30.0
# Trails have the very points of their paths. Any wider, and the first metres of a side
# path are taken for the trail.
ON_TRAIL_M = 1.0
NEAR_END_M = 15.0
# Two trails that share this much of both are the same hike
SAME_HIKE_SHARE = 0.8
SAME_HIKE_M = 30.0
# Mapped loops are looked for this near trails we have, and of these lengths
NEAR_OURS_DEGREES = 0.03
SAME_PLACE_DEGREES = 0.005
MIN_LOOP_M, MAX_LOOP_M = 1_609.0, 40_234.0
# Parts of a longer trail, and names that say nothing without the park's own map
NOT_A_HIKE = re.compile(
    r"\b(stage|section|segment) \d"
    r"|^(red|orange|yellow|green|blue|white|purple|nature) (trail|loop)$",
    re.IGNORECASE,
)


@dataclass
class WayBack:
    points: list[list[float]]
    length_m: float
    along: list[str]  # The names of the paths it follows


UNREAD = "the map file couldn't be read"


@dataclass
class Closed:
    route_id: int
    name: str
    area: Optional[str]
    old_m: float
    way: Optional[WayBack] = None
    why_not: Optional[str] = None


@dataclass
class _Paths:
    """The ways around a trail, in metres."""

    at: dict = field(default_factory=dict)
    links: dict = field(default_factory=lambda: defaultdict(dict))

    def add(self, way, scale) -> None:
        is_road = way.tags["highway"] in ROADS and not (
            {way.tags.get("motor_vehicle"), way.tags.get("access")} & {"no", "private"}
            or (
                way.tags["highway"] == "service"
                and way.tags.get("motor_vehicle") not in ("yes", "designated")
            )
        )
        info = (way.tags.get("name", ""), is_road)
        for node, (lon, lat) in zip(way.nodes, way.coords):
            self.at[node] = (lon * scale[0], lat * scale[1], lon, lat)
        for a, b in zip(way.nodes, way.nodes[1:]):
            if a != b:
                step = math.dist(self.at[a][:2], self.at[b][:2])
                self.links[a].setdefault(b, (step, info))
                self.links[b].setdefault(a, (step, info))

    def nearest(self, x: float, y: float) -> Optional[int]:
        best = min(
            self.at, key=lambda n: math.dist(self.at[n][:2], (x, y)), default=None
        )
        if best is None or math.dist(self.at[best][:2], (x, y)) > SNAP_M:
            return None
        return best

    def on(self, line: LineString) -> set[frozenset]:
        """The steps that are part of the trail itself."""
        corridor = line.buffer(ON_TRAIL_M)
        shapely.prepare(corridor)
        nodes = list(self.at)
        inside = shapely.contains_xy(corridor, [self.at[n][:2] for n in nodes])
        near = {node for node, is_in in zip(nodes, inside) if is_in}
        return {
            frozenset((a, b))
            for a in near
            for b in self.links[a]
            if b in near
            and corridor.contains(LineString([self.at[a][:2], self.at[b][:2]]))
        }

    def shortest(
        self, start: int, end: int, without: set, longest_m: float, avoid=frozenset()
    ) -> Optional[list[int]]:
        """Steps to `avoid` count three times."""
        cost, came_from, queue = {start: 0.0}, {}, [(0.0, start)]
        while queue:
            so_far, node = heapq.heappop(queue)
            if node == end:
                path = [node]
                while path[-1] != start:
                    path.append(came_from[path[-1]])
                return path[::-1]
            if so_far > cost[node]:
                continue
            for other, (step, _) in self.links[node].items():
                key = frozenset((node, other))
                if key in without:
                    continue
                further = so_far + step * (3 if key in avoid else 1)
                if further <= longest_m and further < cost.get(other, math.inf):
                    cost[other], came_from[other] = further, node
                    heapq.heappush(queue, (further, other))
        return None

    def length(self, path: list[int]) -> float:
        return sum(self.links[a][b][0] for a, b in zip(path, path[1:]))


def _crosses(way: LineString, line: LineString) -> bool:
    """Whether a way meets the trail in between, and not only where it starts and ends."""
    ends = shapely.MultiPoint([way.coords[0], way.coords[-1]]).buffer(NEAR_END_M)
    return way.difference(ends).intersects(line)


def find_way_back(line: LineString, ways: list) -> tuple[Optional[WayBack], str]:
    """The way from a trail's end to its start, or else why there is none to add."""
    latitude = line.centroid.y
    scale = metres_per_degree(latitude)
    paths = _Paths()
    for way in ways:
        paths.add(way, scale)
    flat = in_metres(line, latitude)
    first, last = paths.nearest(*flat.coords[0]), paths.nearest(*flat.coords[-1])
    if first is None or last is None:
        return None, "an end isn't on a mapped path"
    own, most_m = paths.on(flat), MAX_BACK_SHARE * flat.length
    path = paths.shortest(last, first, own, most_m)
    if first == last or not path:
        return None, "no short way back"
    length = paths.length(path)
    steps = [(paths.links[a][b], a, b) for a, b in zip(path, path[1:])]
    if sum(step for (step, info), _, _ in steps if info[1]) > MAX_ROAD_SHARE * length:
        return None, "the way back is on a road"
    if _crosses(LineString([paths.at[node][:2] for node in path]), flat):
        return None, "the way back crosses the trail"
    used = {frozenset((a, b)) for _, a, b in steps}
    others = [paths.shortest(last, first, own, 3 * AS_GOOD * length, used)]
    # That one can be too long and hide a shorter one that shares more. So also go round
    # each part between two forks
    for a, b in zip(path, path[1:]):
        if a == path[0] or len(paths.links[a]) > 2:
            blocked = own | {frozenset((a, b))}
            others.append(paths.shortest(last, first, blocked, AS_GOOD * length))
    for other in others:
        if not other or paths.length(other) > AS_GOOD * length:
            continue
        apart = sum(
            paths.links[a][b][0]
            for a, b in zip(other, other[1:])
            if frozenset((a, b)) not in used
        )
        if apart > DIFFERENT_SHARE * length:
            return None, "more than one way back"
    names = dict.fromkeys(info[0] for (_, info), _, _ in steps if info[0])
    points = [list(paths.at[node][2:]) for node in path]
    return WayBack(points, geodesic_length(points), list(names)), ""


def _same_hike(line: LineString, others: list[LineString]) -> bool:
    latitude = line.centroid.y
    flat = in_metres(line, latitude)
    around = flat.buffer(SAME_HIKE_M)
    for other in others:
        other = in_metres(other, latitude)
        if (
            other.intersection(around).length >= SAME_HIKE_SHARE * other.length
            and flat.intersection(other.buffer(SAME_HIKE_M)).length
            >= SAME_HIKE_SHARE * flat.length
        ):
            return True
    return False


def _open_loops(session: Session, bbox: Optional[str]) -> list[CanonicalRoute]:
    """Not those an admin gave another start or end, or is asked about."""
    decided = select(TrailApproach.route_id).where(TrailApproach.status != "kept")
    stmt = select(CanonicalRoute).where(
        CanonicalRoute.parent_id.is_(None),
        CanonicalRoute.shape == "out_and_back",
        CanonicalRoute.way_back.is_(None),
        CanonicalRoute.is_inactive.is_not(True),
        CanonicalRoute.name.icontains("loop"),
        CanonicalRoute.id.not_in(decided),
        CanonicalRoute.id.not_in(select(TrailEnd.route_id)),
    )
    if bbox:
        south, west, north, east = (float(value) for value in bbox.split(","))
        area = func.ST_MakeEnvelope(west, south, east, north, 4326)
        stmt = stmt.where(CanonicalRoute.geometry.op("&&")(area))
    found = session.exec(stmt.order_by(CanonicalRoute.id)).all()
    return [
        route
        for route in found
        if LOOP.search(route.name)
        and not NOT_THE_LOOP.search(route.name)
        and not is_vehicle_name(route.name)
    ]


def _is_open(tags: dict) -> bool:
    foot = tags.get("foot")
    is_shut = foot in ("no", "private") or (
        tags.get("access") in ("no", "private")
        and foot not in ("yes", "designated", "permissive", "permit")
    )
    return (
        tags["highway"] in FOOTPATHS + ROADS
        and not is_shut
        and not is_inactive_way(tags)
    )


def _ways_back(map_file: Path, trails: list[tuple[int, LineString]]) -> dict:
    """By route id: the way back, and why there is none."""
    # Half of the trail is the most the way back can be, so it stays this near
    boxes = [
        box(*line.bounds).buffer(
            geodesic_length(line.coords) * MAX_BACK_SHARE / 2 / 70_000 + 0.001,
            join_style="mitre",
        )
        for _, line in trails
    ]
    tree, near = shapely.STRtree(boxes), defaultdict(list)
    for way in ways_within(map_file, boxes):
        if _is_open(way.tags):
            for i in tree.query(way.line, "intersects"):
                near[int(i)].append(way)
    return {id: find_way_back(line, near[i]) for i, (id, line) in enumerate(trails)}


def close_loops(
    session: Session,
    bbox: Optional[str] = None,
    dry_run: bool = False,
    only: Optional[set[int]] = None,
) -> list[Closed]:
    """
    Needs downloaded map files, and leaves trails elsewhere alone. Hikes and sections
    keep their place, since the way back comes after the trail's end.
    """
    by_file, found = defaultdict(list), []
    for route in _open_loops(session, bbox):
        if only and route.id not in only:
            continue
        line = to_shape(route.geometry)
        loop = Closed(route.id, route.name, route.area, geodesic_length(line.coords))
        found.append(loop)
        west, south, east, north = line.bounds
        map_file = find_map(f"{south},{west},{north},{east}")
        if map_file:
            by_file[map_file].append((loop, line))
        else:
            loop.why_not = "no map file"
    session.commit()  # Holds nothing in the database during the slow part
    for map_file, loops in by_file.items():
        try:
            ways = _ways_back(map_file, [(loop.route_id, line) for loop, line in loops])
        except MapFileError as e:
            logger.error(e)
            for loop, _ in loops:
                loop.why_not = UNREAD
            continue
        for loop, line in loops:
            way, loop.why_not = ways[loop.route_id]
            whole = way and with_way_back(line, way.points)
            if not whole:
                continue
            if TrailLine.of(whole).shape == "out_and_back":
                loop.why_not = "it goes back beside itself"
                continue
            nearby = session.exec(
                select(CanonicalRoute.geometry).where(
                    CanonicalRoute.id != loop.route_id,
                    CanonicalRoute.parent_id.is_(None),
                    CanonicalRoute.geometry.op("&&")(from_shape(whole, srid=4326)),
                )
            ).all()
            if _same_hike(whole, [to_shape(other) for other in nearby]):
                loop.why_not = "we have that loop already"
                continue
            loop.way = way
            if dry_run:
                continue
            route = session.exec(
                select(CanonicalRoute)
                .where(CanonicalRoute.id == loop.route_id)
                .with_for_update(key_share=True)
                .execution_options(populate_existing=True)
            ).first()
            # Also not if an import turned it round meanwhile
            if route and to_shape(route.geometry).equals_exact(line, 0):
                route.geometry = from_shape(whole, srid=4326)
                route.length_m = TrailLine.of(whole).length
                route.way_back = way.points
                session.add(route)
            session.commit()
    return found


def mapped_loops(session: Session, map_files: list[Path]) -> list[dict]:
    """
    Loops that somebody mapped as a hiking route near our trails, but just outside the
    areas that were imported. As OpenStreetMap elements, for import_trails.
    """
    rows = session.exec(
        select(
            CanonicalRoute.osm_id, CanonicalRoute.name, CanonicalRoute.geometry
        ).where(CanonicalRoute.parent_id.is_(None))
    ).all()
    session.commit()
    known, names = {row[0] for row in rows}, [row[1] for row in rows]
    lines = [to_shape(row[2]) for row in rows]
    tree, found = shapely.STRtree(lines), {}
    for map_file in map_files:
        for element in hiking_routes(map_file):
            name = element["tags"].get("name")
            if not name or NOT_A_HIKE.search(name):
                continue
            if element["id"] in known or element["id"] in found:
                continue
            line = osm_element_to_line(element)
            if line is None or why_left_out(element, ()) or is_inactive(element):
                continue
            trail = TrailLine.of(line)
            if (
                not MIN_LOOP_M <= trail.length <= MAX_LOOP_M
                or trail.shape != "loop"
                or not len(tree.query(line, "dwithin", NEAR_OURS_DEGREES))
            ):
                continue
            near = tree.query(line, "dwithin", SAME_PLACE_DEGREES)
            if any(have_same_name(names[i], name) for i in near):
                continue
            if _same_hike(line, [lines[i] for i in near]):
                continue
            found[element["id"]] = element
    return list(found.values())
