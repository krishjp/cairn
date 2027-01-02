"""
Takes trails on to the viewpoint or waterfall they are hiked for. OpenStreetMap's "Canyon
Acres Trail" stops where a path without a name goes on to the top, and trails are put
together from paths with a name.

Only where nobody has to guess: the place is a short walk on from the trail's far end, and
that end is where people leave the trail for it. Imports do this every time.
"""

import heapq
import logging
import math
import re
from collections import defaultdict
from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional

import osmium
import shapely
from geoalchemy2.shape import from_shape, to_shape
from shapely.geometry import LineString, Point
from sqlmodel import Session, func, select

from app.models.models import CanonicalRoute, OfficialTrail, TrailEnd, TrailPoint
from app.services import osm_files
from app.services.approaches import PathNetwork
from app.services.trail_line import METERS_PER_DEGREE, TrailLine, geodesic_length
from app.services.trail_names import is_loop_name, without_via

logger = logging.getLogger(__name__)

# How far the walk on from the trail's end can be, also as a share of the trail
MAX_STRETCH_M = 300.0
MAX_SHARE = 0.5
# A way with more places than this where another path leaves it is a guess
MAX_FORKS = 2
# Lines this close are along the same ground
SAME_LINE_M = 2.0
# A path this close to the place gets there, and so does a trail
AT_PLACE_M = 30.0

Spot = tuple[float, float]


@dataclass
class Place:
    name: str
    kind: str
    at: Spot


@dataclass
class Stretch:
    place: Place
    points: list[Spot]  # From the trail's end

    @property
    def length_m(self) -> float:
        return geodesic_length(self.points)


def place_kind(tags: Mapping[str, str]) -> Optional[str]:
    if tags.get("waterway") == "waterfall":
        return "waterfall"
    return "viewpoint" if tags.get("tourism") == "viewpoint" else None


class Places:
    def __init__(self, places: Iterable[Place]):
        self._places = list(places)
        self._tree = shapely.STRtree([Point(place.at) for place in self._places])

    def near(self, spot: Spot, metres: float) -> list[Place]:
        reach = metres / METERS_PER_DEGREE / math.cos(math.radians(spot[1]))
        found = self._tree.query(Point(spot), "dwithin", reach)
        return [
            place
            for place in (self._places[i] for i in sorted(found))
            if geodesic_length([spot, place.at]) <= metres
        ]


def places_in(context: Iterable[dict[str, Any]]) -> Places:
    """From what imports know of the places along trails."""
    found = []
    for element in context:
        tags = element.get("tags", {})
        name, kind = tags.get("name", "").strip(), place_kind(tags)
        if element["type"] == "node" and name and kind:
            found.append(Place(name, kind, (element["lon"], element["lat"])))
    return Places(found)


def _way_to_trail(
    start: Spot,
    trail: Collection[Spot],
    network: PathNetwork,
    longest_m: float,
    left_out: Collection[tuple],
) -> Optional[list[Spot]]:
    """The shortest way along paths without a name to the first point of the trail."""
    cost, came_from, queue = {start: 0.0}, {}, [(0.0, start)]
    while queue:
        so_far, point = heapq.heappop(queue)
        if so_far > cost[point]:
            continue
        if point in trail:
            way = [point]
            while way[-1] != start:
                way.append(came_from[way[-1]])
            return way
        for other, step in network.unnamed.get(point, {}).items():
            if (point, other) in left_out:
                continue
            further = so_far + step
            if further <= longest_m and further < cost.get(other, math.inf):
                cost[other], came_from[other] = further, point
                heapq.heappush(queue, (further, other))
    return None


def _forks(way: list[Spot], network: PathNetwork) -> int:
    """How many places between the ends of a way have another path leaving it."""
    return sum(
        bool(network.links[point].keys() - {before, after})
        for before, point, after in zip(way, way[1:], way[2:])
    )


def _is_named_after(name: str, place: str) -> bool:
    """As whole words: "Arch Trail" is for the Arch, and "Larch Trail" isn't."""
    words = rf"(?<!\w){re.escape(place)}(?!\w)"
    return bool(re.search(words, without_via(name), re.IGNORECASE))


def find_stretch(
    name: str, line: LineString, places: Places, network: PathNetwork
) -> Optional[Stretch]:
    """What a trail misses to the nearest place past its far end, if anything."""
    if is_loop_name(without_via(name)):
        return None  # It goes on round, and the map misses a part
    points = [tuple(point[:2]) for point in line.coords]
    end = points[-1]
    near = places.near(end, MAX_STRETCH_M)
    if not near or end not in network.unnamed:
        return None
    trail = TrailLine.of(line)
    if trail.shape != "out_and_back":
        return None
    if any(geodesic_length([end, place.at]) <= AT_PLACE_M for place in near):
        return None  # It is at one already
    longest_m = min(MAX_STRETCH_M, MAX_SHARE * trail.length)
    found = []
    for place in near:
        if trail.locate(*place.at)[1] <= AT_PLACE_M:
            continue
        # A trail that is named after the place is known to go there, by any way
        is_its_own = _is_named_after(name, place.name)
        left_out = network.pavements
        if not is_its_own:
            left_out = left_out | network.car_tracks
        # Any point of a path this near can be the one to go from
        for near_place in network.points_near(place.at, AT_PLACE_M):
            way = _way_to_trail(near_place, set(points), network, longest_m, left_out)
            if (
                way
                and way[0] == end
                and len(way) > 1
                and (is_its_own or _forks(way, network) <= MAX_FORKS)
            ):
                found.append(Stretch(place, way))
    return min(found, key=lambda stretch: stretch.length_m, default=None)


def with_stretch(line: LineString, stretch: Stretch) -> LineString:
    return LineString([*(point[:2] for point in line.coords), *stretch.points[1:]])


def as_before(line: LineString, old: LineString) -> LineString:
    """
    The line with the last stretch that the trail has, for imports that couldn't find out
    where the paths around it go. Only for a trail that ends at a place, or any part the
    map took off its end would come back.
    """
    trail = TrailLine.of(old)
    points = [tuple(point[:2]) for point in line.coords]
    # The map may have more or fewer points along the same ground
    where = [trail.locate(*point) for point in points]
    ends_at = where[-1][0]
    left_m = trail.length - ends_at
    if (
        any(away > SAME_LINE_M for _, away in where)
        or where[0][0] > SAME_LINE_M
        or not SAME_LINE_M < left_m <= MAX_STRETCH_M
    ):
        return line
    rest = [
        tuple(point[:2])
        for point, at in zip(old.coords, trail.vertices_at)
        if at > ends_at + SAME_LINE_M
    ]
    return LineString([*points, *rest])


@dataclass
class Extended:
    route_id: int
    name: str
    area: Optional[str]
    old_m: float
    stretch: Stretch


def _places_of(map_file: Path) -> Places:
    found = []
    nodes = osmium.FileProcessor(str(map_file), osmium.osm.NODE)
    wanted = osmium.filter.TagFilter(
        ("tourism", "viewpoint"), ("waterway", "waterfall")
    )
    for node in nodes.with_filter(wanted):
        name = node.tags.get("name", "").strip()
        if name:
            at = (node.location.lon, node.location.lat)
            found.append(Place(name, place_kind(node.tags), at))
    return Places(found)


def _stretches(
    map_file: Path, trails: list[tuple[CanonicalRoute, LineString]]
) -> list[tuple[int, Stretch]]:
    """By the place of the trail in the list."""
    places = _places_of(map_file)
    ends = [line.coords[-1][:2] for _, line in trails]
    ids = [i for i, end in enumerate(ends) if places.near(end, MAX_STRETCH_M)]
    if not ids:
        return []
    boxes = [
        Point(ends[i]).buffer(
            1.1 * MAX_STRETCH_M / METERS_PER_DEGREE / math.cos(math.radians(ends[i][1]))
        )
        for i in ids
    ]
    tree, ways = shapely.STRtree(boxes), defaultdict(list)
    for way in osm_files.ways_within(map_file, boxes):
        if osm_files.is_walked(way.tags):
            geometry = [{"lon": lon, "lat": lat} for lon, lat in way.coords]
            element = {"type": "way", "tags": way.tags, "geometry": geometry}
            for j in tree.query(way.line, "intersects"):
                ways[ids[int(j)]].append(element)
    found = []
    for i in ids:
        stretch = find_stretch(
            trails[i][0].name, trails[i][1], places, PathNetwork(ways[i], [])
        )
        if stretch:
            found.append((i, stretch))
    return found


def _save(route_id: int, line: LineString, stretch: Stretch, session: Session) -> bool:
    """False if the trail was changed meanwhile."""
    route = session.exec(
        select(CanonicalRoute)
        .where(CanonicalRoute.id == route_id)
        .with_for_update(key_share=True)
        .execution_options(populate_existing=True)
    ).first()
    if not route or not to_shape(route.geometry).equals_exact(line, 0):
        return False
    whole = with_stretch(line, stretch)
    route.geometry = from_shape(whole, srid=4326)
    route.length_m = TrailLine.of(whole).length
    # It may have been on the old line already, where that came nearest
    old = TrailLine.of(line)
    nearest_m = old.locate(*stretch.place.at)[0]
    passed = session.exec(
        select(TrailPoint).where(
            TrailPoint.route_id == route_id,
            TrailPoint.name == stretch.place.name,
            TrailPoint.kind == stretch.place.kind,
            # Not another place of the same name further back
            func.abs(TrailPoint.distance_m - nearest_m) <= AT_PLACE_M,
        )
    ).all()
    for point in passed:
        session.delete(point)
    session.add(
        TrailPoint(
            route_id=route_id,
            name=stretch.place.name,
            kind=stretch.place.kind,
            distance_m=route.length_m,
        )
    )
    return True


def add_stretches(
    session: Session, dry_run: bool = False, only: Collection[int] = ()
) -> list[Extended]:
    """
    For the trails we have. Needs downloaded map files, and leaves trails elsewhere
    alone. Hikes and sections keep their place, since it comes after the trail's end.
    """
    official = select(OfficialTrail.route_id).where(
        OfficialTrail.status == "used", OfficialTrail.route_id.is_not(None)
    )
    stmt = select(
        CanonicalRoute.id,
        CanonicalRoute.name,
        CanonicalRoute.area,
        CanonicalRoute.geometry,
    ).where(
        CanonicalRoute.parent_id.is_(None),
        CanonicalRoute.shape == "out_and_back",
        CanonicalRoute.is_inactive.is_not(True),
        CanonicalRoute.id.not_in(official),
        CanonicalRoute.id.not_in(
            select(TrailEnd.route_id).where(TrailEnd.status == "ended")
        ),
    )
    if only:
        stmt = stmt.where(CanonicalRoute.id.in_(only))
    rows = session.exec(stmt.order_by(CanonicalRoute.id)).all()
    session.commit()  # Holds nothing in the database during the slow part
    left = [(row, to_shape(row.geometry)) for row in rows]
    found: list[Extended] = []
    outlines = osm_files.MAPS.glob(f"*{osm_files.OUTLINE_SUFFIX}")
    files = [(o, o.with_name(o.stem + osm_files.MAP_SUFFIX)) for o in outlines]
    files = [(o, f) for o, f in files if f.exists()]
    for outline, map_file in sorted(files, key=lambda pair: pair[1].stat().st_size):
        area = osm_files.read_outline(outline)
        shapely.prepare(area)
        here, rest = [], []
        for trail in left:
            (here if area.covers(trail[1]) else rest).append(trail)
        left = rest
        if not here:
            continue
        try:
            stretches = _stretches(map_file, here)
        except osm_files.MapFileError as e:
            logger.error(e)
            continue
        for i, stretch in stretches:
            row, line = here[i]
            if dry_run or _save(row.id, line, stretch, session):
                old_m = TrailLine.of(line).length
                found.append(Extended(row.id, row.name, row.area, old_m, stretch))
            session.commit()
    return found
