"""
Adds the hike to a peak, viewpoint or waterfall that is a real walk off a trail, such as
"West Baldy via Baldy Bowl Trail": along the trail to where a path without a name leaves
it, then that path. The hike sets out where the trail is nearest a road before that,
which for a long trail is far from its first point. The trail itself stays as it is.

A place nearer to a trail than that is on the way, and search finds it by that trail.
"""

import heapq
import logging
import math
from collections import defaultdict
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

import numpy as np
import osmium
import shapely
from geoalchemy2.shape import from_shape, to_shape
from shapely.geometry import LineString, Point, box
from sqlmodel import Session, select

from app.core.config import settings
from app.models.models import CanonicalRoute, TrailEnd, TrailNotice, TrailPoint
from app.services import osm_files
from app.services.approaches import ACCESS_REACH_M
from app.services.last_stretch import _is_named_after
from app.services.place_trails import (
    AT_PLACE_M,
    MAX_WAY_M,
    REACHED_M,
    _near_any,
    _Paths,
    is_for_hikers,
    is_goal,
)
from app.services.osm_lines import MIN_TRAIL_M
from app.services.trail_line import METERS_PER_DEGREE, TrailLine, geodesic_length
from app.services.trail_names import have_same_name, without_via

logger = logging.getLogger(__name__)

# A place this short a walk from a trail, about 300 ft, is on the way past it
ON_THE_WAY_M = 90.0
# A place that a trail passes close by, but is a long walk from, is up a cliff or across
# a river from it
MAX_PAST_M = 300.0
# Places to leave from that are about as near, among which the shortest hike is taken
ABOUT_AS_NEAR_M = 30.0
# People walk this far up a road closed to drivers to where a trail starts
GATED_M = 400.0
# Degrees: places are done a square at a time, with the paths this far around it
TILE = 0.25
AROUND_TILE = 0.1

Spot = tuple[float, float]


@dataclass
class Goal:
    name: str
    kind: str
    at: Spot


@dataclass
class Trail:
    id: int
    name: str
    points: list[Spot]


@dataclass
class Hike:
    goal: Goal
    base: Trail
    points: list[Spot]  # From the base trail's start to the place
    # Where along the base trail it sets out and leaves it. Less there when it goes
    # the other way along the trail than the trail does
    from_m: float
    to_m: float

    @property
    def base_m(self) -> float:
        return abs(self.to_m - self.from_m)

    @property
    def name(self) -> str:
        return f"{self.goal.name} via {without_via(self.base.name)}"


def _degrees(metres: float, latitude: float) -> float:
    return metres / METERS_PER_DEGREE / math.cos(math.radians(latitude))


def _ways_off(
    paths: _Paths,
    spot: Spot,
    on_trails: Mapping[Spot, Sequence[int]],
    left_out: Collection[int],
) -> list[tuple[float, list[Spot]]]:
    """
    The shortest ways to a place from the trails nearest to it along the paths, each
    from the trail on. With how far each is.
    """
    cost, next_to, queue = {spot: 0.0}, {}, [(0.0, spot)]
    found: list[tuple[float, list[Spot]]] = []
    while queue:
        so_far, here = heapq.heappop(queue)
        if found and so_far > found[0][0] + ABOUT_AS_NEAR_M:
            break
        if so_far > cost[here]:
            continue
        if any(i not in left_out for i in on_trails.get(here, ())):
            way = [here]
            while way[-1] != spot:
                way.append(next_to[way[-1]])
            found.append((so_far, way))
            continue  # Not along a trail and off it again
        for other, (step, _) in paths.steps[here].items():
            further = so_far + step
            if further <= MAX_WAY_M and further < cost.get(other, math.inf):
                cost[other], next_to[other] = further, here
                heapq.heappush(queue, (further, other))
    return found


def find_hikes(
    goals: Sequence[Goal],
    paths: _Paths,
    trails: Sequence[Trail],
    starts: Mapping[int, Collection[int]],
) -> list[Hike]:
    """`starts` are the points of each trail, by its id, that a hike can set out from."""
    if not trails:
        return []
    lines = [LineString(trail.points) for trail in trails]
    tree = shapely.STRtree(lines)

    def near(at: Spot, metres: float) -> set[int]:
        reach = _degrees(metres, at[1])
        return {int(i) for i in tree.query(Point(at), "dwithin", reach)}

    # The points of the trails that can be set out on. Others, such as a short one deep in
    # the hills, are walked past on the way to one of these
    on_any: dict[Spot, list[int]] = defaultdict(list)
    for i, trail in enumerate(trails):
        if starts.get(trail.id):
            for point in dict.fromkeys(trail.points):
                on_any[point].append(i)
    measured: dict[int, np.ndarray] = {}

    def at_m(i: int) -> np.ndarray:
        """How far along a trail each of its points is."""
        if i not in measured:
            measured[i] = TrailLine.of(LineString(trails[i].points)).vertices_at
        return measured[i]

    found = []
    for goal in goals:
        passing = near(goal.at, AT_PLACE_M)
        ending, has_hike = set(), False
        for i in passing:
            points = trails[i].points
            for end, other in ((0, len(points) - 1), (len(points) - 1, 0)):
                if geodesic_length([points[end], goal.at]) <= AT_PLACE_M:
                    ending.add(i)
                    has_hike = has_hike or other in starts.get(trails[i].id, ())
        # A short trail to it from deep in the hills is no hike from a road
        if has_hike or passing - ending:
            continue
        spot = paths.nearest(goal.at)
        if not spot:
            continue
        ways = _ways_off(paths, spot, on_any, ending)
        if not ways or ways[0][0] <= ON_THE_WAY_M:
            continue
        if ways[0][0] > MAX_PAST_M and near(goal.at, REACHED_M) - ending:
            continue
        hikes = []
        for length, way in ways:
            for i in on_any[way[0]]:
                trail = trails[i]
                if i in ending:
                    continue
                junction, along_m = trail.points.index(way[0]), at_m(i)
                start = min(
                    starts[trail.id],
                    key=lambda s: (abs(along_m[s] - along_m[junction]), s),
                )
                along = (
                    trail.points[start : junction + 1]
                    if start <= junction
                    else trail.points[junction : start + 1][::-1]
                )
                hike = Hike(
                    goal,
                    trail,
                    [*along, *way[1:]],
                    float(along_m[start]),
                    float(along_m[junction]),
                )
                total = hike.base_m + length
                if total >= MIN_TRAIL_M:
                    hikes.append((total, trail.id, hike))
        if not hikes:
            continue
        hike = min(hikes, key=lambda h: h[:2])[2]
        # A trail named after the place is the one to it, though it stops short
        if not _is_named_after(hike.base.name, goal.name):
            found.append(hike)
    return found


def find_starts(
    trails: Sequence[Trail], roads: Sequence[LineString], parkings: Sequence[Spot]
) -> dict[int, set[int]]:
    """
    The points of each trail by a road or parking, and its first one if that is a walk
    up a closed road from one.
    """
    stops = [*roads, *(Point(at) for at in parkings)]
    if not stops or not trails:
        return {}
    tree = shapely.STRtree(stops)
    latitude = trails[0].points[0][1]
    points = [(t.id, n, at) for t in trails for n, at in enumerate(t.points)]
    spots = shapely.points([at for _, _, at in points])
    near, _ = tree.query(spots, "dwithin", distance=_degrees(ACCESS_REACH_M, latitude))
    found: dict[int, set[int]] = defaultdict(set)
    for i in set(near.tolist()):
        found[points[i][0]].add(points[i][1])
    for trail in trails:
        reach = _degrees(GATED_M, trail.points[0][1])
        if len(tree.query(Point(trail.points[0]), "dwithin", reach)):
            found[trail.id].add(0)
            if trail.points[0] == trail.points[-1]:
                found[trail.id].add(len(trail.points) - 1)
    return dict(found)


def _kind(tags) -> str:
    if tags.get("natural") == "peak":
        return "peak"
    return "viewpoint" if tags.get("tourism") == "viewpoint" else "waterfall"


def _goals(map_file: Path) -> list[Goal]:
    nodes = osmium.FileProcessor(str(map_file), osmium.osm.NODE)
    wanted = osmium.filter.KeyFilter("natural", "tourism", "waterway")
    return [
        Goal(
            node.tags["name"].strip(),
            _kind(node.tags),
            (node.location.lon, node.location.lat),
        )
        for node in nodes.with_filter(wanted)
        if is_goal(node.tags)
    ]


def _parkings(map_file: Path) -> list[Spot]:
    nodes = osmium.FileProcessor(str(map_file), osmium.osm.NODE)
    wanted = osmium.filter.TagFilter(("amenity", "parking"))
    return [
        (node.location.lon, node.location.lat)
        for node in nodes.with_filter(wanted)
        if osm_files._is_open_parking(node.tags)
    ]


def _hikes_of(map_file: Path, trails: list[Trail]) -> list[Hike]:
    lines = [LineString(trail.points) for trail in trails]
    tree = shapely.STRtree(lines)
    west, south, east, north = shapely.total_bounds(lines)
    squares: dict[tuple[int, int], list[Goal]] = defaultdict(list)
    for goal in _goals(map_file):
        lon, lat = goal.at
        if west - AROUND_TILE <= lon <= east + AROUND_TILE and (
            south - AROUND_TILE <= lat <= north + AROUND_TILE
        ):
            squares[(math.floor(lon / TILE), math.floor(lat / TILE))].append(goal)
    parkings = _parkings(map_file)
    found = []
    for (x, y), goals in sorted(squares.items()):
        around = box(x * TILE, y * TILE, (x + 1) * TILE, (y + 1) * TILE)
        around = around.buffer(AROUND_TILE, join_style="mitre")
        here = [trails[int(i)] for i in sorted(tree.query(around, "intersects"))]
        if not here:
            continue
        ways, roads = [], []
        for way in osm_files.ways_within(map_file, [around]):
            tags = way.tags
            if osm_files._is_road(tags):
                roads.append(way.line)
            if (
                osm_files.is_link(tags)
                and osm_files.is_walked(tags)
                and is_for_hikers(tags)
            ):
                geometry = [{"lon": lon, "lat": lat} for lon, lat in way.coords]
                ways.append({"id": way.id, "tags": tags, "geometry": geometry})
        nodes = [{"lon": g.at[0], "lat": g.at[1]} for g in goals]
        stops = [at for at in parkings if around.covers(Point(at))]
        starts = find_starts(here, roads, stops)
        found += find_hikes(goals, _Paths(_near_any(ways, nodes)), here, starts)
    return found


def _is_added(hike: Hike, session: Session) -> bool:
    """Whether this hike, or one by another trail to the place, is there already."""
    start = f"{hike.goal.name} via "
    named = select(CanonicalRoute).where(
        CanonicalRoute.name.startswith(start, autoescape=True)
    )
    return any(
        geodesic_length([end[:2], hike.goal.at]) <= AT_PLACE_M
        for route in session.exec(named).all()
        for coords in [to_shape(route.geometry).coords]
        for end in (coords[0], coords[-1])
    )


def _save(hike: Hike, session: Session) -> bool:
    """False if the base trail was changed meanwhile."""
    base = session.exec(
        select(CanonicalRoute)
        .where(CanonicalRoute.id == hike.base.id)
        .with_for_update(key_share=True)
        .execution_options(populate_existing=True)
    ).first()
    if not base or [p[:2] for p in to_shape(base.geometry).coords] != hike.base.points:
        return False
    line = LineString(hike.points)
    added = CanonicalRoute(
        name=hike.name,
        geometry=from_shape(line, srid=4326),
        length_m=TrailLine.of(line).length,
        area=base.area,
        rating_sigma=settings.RANKING_INITIAL_SIGMA,
    )
    session.add(added)
    session.flush()
    way = 1 if hike.from_m <= hike.to_m else -1
    for point in session.exec(
        select(TrailPoint).where(TrailPoint.route_id == base.id)
    ).all():
        along = way * (point.distance_m - hike.from_m)
        # The place may be on the base already, as search found it there
        if 0 <= along <= hike.base_m and not have_same_name(point.name, hike.goal.name):
            session.add(
                TrailPoint(
                    route_id=added.id,
                    name=point.name,
                    kind=point.kind,
                    distance_m=along,
                )
            )
    session.add(
        TrailPoint(
            route_id=added.id,
            name=hike.goal.name,
            kind=hike.goal.kind,
            distance_m=added.length_m,
        )
    )
    # Permits and closures hold however far people go
    for notice in session.exec(
        select(TrailNotice).where(
            TrailNotice.route_id == base.id, TrailNotice.ended_at.is_(None)
        )
    ).all():
        fields = notice.model_dump(exclude={"id", "route_id"})
        session.add(TrailNotice(route_id=added.id, **fields))
    return True


def add_place_hikes(
    session: Session, dry_run: bool = False, area: Optional[str] = None
) -> list[Hike]:
    """
    For the trails we have, or those of one park or forest. Needs downloaded map files,
    and leaves trails elsewhere alone.
    """
    stmt = select(
        CanonicalRoute.id, CanonicalRoute.name, CanonicalRoute.geometry
    ).where(
        CanonicalRoute.parent_id.is_(None),
        CanonicalRoute.is_inactive.is_not(True),
        CanonicalRoute.id.not_in(
            select(TrailEnd.route_id).where(TrailEnd.status == "ended")
        ),
    )
    if area:
        stmt = stmt.where(CanonicalRoute.area == area)
    rows = session.exec(stmt.order_by(CanonicalRoute.id)).all()
    session.commit()  # Holds nothing in the database during the slow part
    left = [
        Trail(row.id, row.name, [p[:2] for p in to_shape(row.geometry).coords])
        for row in rows
    ]
    found: list[Hike] = []
    taken: list[Hike] = []
    outlines = osm_files.MAPS.glob(f"*{osm_files.OUTLINE_SUFFIX}")
    files = [(o, o.with_name(o.stem + osm_files.MAP_SUFFIX)) for o in outlines]
    files = [(o, f) for o, f in files if f.exists()]
    for outline, map_file in sorted(files, key=lambda pair: pair[1].stat().st_size):
        covered = osm_files.read_outline(outline)
        shapely.prepare(covered)
        here, rest = [], []
        for trail in left:
            line = LineString(trail.points)
            (here if covered.covers(line) else rest).append(trail)
        left = rest
        if not here:
            continue
        try:
            hikes = _hikes_of(map_file, here)
        except osm_files.MapFileError as e:
            logger.error(e)
            continue
        for hike in hikes:
            # A place can be mapped twice, as a peak and as a viewpoint
            if any(
                have_same_name(hike.goal.name, other.goal.name)
                and geodesic_length([hike.goal.at, other.goal.at]) <= REACHED_M
                for other in taken
            ) or _is_added(hike, session):
                continue
            if dry_run or _save(hike, session):
                taken.append(hike)
                found.append(hike)
            session.commit()
    return found
