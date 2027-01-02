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
from sqlmodel import Session, func, select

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
    metres_from,
    near_m,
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
    usable: bool = True  # Whether hikes can go by it, or it only counts as there


@dataclass
class Hike:
    goal: Goal
    base: Trail
    points: list[Spot]  # From the base trail's start to the place
    # Where along the base trail it sets out and leaves it
    from_m: float
    to_m: float
    forward: bool = True  # The way the trail goes, or back along it
    round_m: float = 0.0  # How far round the base is, if it ends where it starts

    def along(self, distance_m: float) -> float:
        """How far into the hike a point that far along the base trail is."""
        away = distance_m - self.from_m if self.forward else self.from_m - distance_m
        return away % self.round_m if self.round_m else away

    @property
    def base_m(self) -> float:
        return self.along(self.to_m)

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


def _hike(
    goal: Goal,
    trail: Trail,
    way: list[Spot],
    along_m: np.ndarray,
    starts: Collection[int],
) -> Hike:
    """Along the trail from its nearest start to where the way leaves it, and then it."""
    junction = trail.points.index(way[0])
    closed = len(trail.points) > 3 and trail.points[0] == trail.points[-1]
    round_m = float(along_m[-1]) if closed else 0.0

    def to_junction(start: int) -> tuple[float, bool]:
        """How far it is, and whether the way the trail goes."""
        ahead = float(along_m[junction] - along_m[start])
        if not closed:
            return abs(ahead), ahead >= 0
        ahead %= round_m
        return min(ahead, round_m - ahead), ahead <= round_m - ahead

    start = min(starts, key=lambda s: (to_junction(s)[0], s))
    forward = to_junction(start)[1]
    step = 1 if forward else -1
    if closed:
        ring = trail.points[:-1]
        count = (step * (junction - start)) % len(ring) + 1
        along = [ring[(start + step * n) % len(ring)] for n in range(count)]
    else:
        along = [trail.points[n] for n in range(start, junction + step, step)]
    return Hike(
        goal,
        trail,
        [*along, *way[1:]],
        float(along_m[start]),
        float(along_m[junction]),
        forward,
        round_m,
    )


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
        return set(near_m(tree, at, metres))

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
        off = (_ways_off(paths, spot, on_any, ending) for spot in paths.near(goal.at))
        ways = next(filter(None, off), [])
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
                hike = _hike(goal, trail, way, at_m(i), starts[trail.id])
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


def _walks_to(walks: _Paths, start: Spot, stops: shapely.STRtree) -> bool:
    """Whether a road or parking is a short walk from there, as by a closed road."""
    cost = {spot: geodesic_length([start, spot]) for spot in walks.near(start)}
    queue = [(far, spot) for spot, far in cost.items()]
    heapq.heapify(queue)
    while queue:
        so_far, here = heapq.heappop(queue)
        if near_m(stops, here, ACCESS_REACH_M):
            return True
        for other, (step, _) in walks.steps[here].items():
            further = so_far + step
            if further <= GATED_M and further < cost.get(other, math.inf):
                cost[other] = further
                heapq.heappush(queue, (further, other))
    return False


def find_starts(
    trails: Sequence[Trail],
    roads: Sequence[LineString],
    parkings: Sequence[Spot],
    walks: _Paths,
) -> dict[int, set[int]]:
    """
    The points of each trail by a road or parking, and its first one if that is a walk
    up a closed road from one. `walks` are the ways people can walk.
    """
    stops = [*roads, *(Point(at) for at in parkings)]
    if not stops or not trails:
        return {}
    tree = shapely.STRtree(stops)
    latitude = max((t.points[0][1] for t in trails), key=abs)
    points = [(t.id, n, at) for t in trails for n, at in enumerate(t.points)]
    spots = shapely.points([at for _, _, at in points])
    near, by = tree.query(spots, "dwithin", distance=_degrees(ACCESS_REACH_M, latitude))
    found: dict[int, set[int]] = defaultdict(set)
    for i, stop in zip(near.tolist(), by.tolist()):
        id, n, at = points[i]
        if n not in found[id] and metres_from(stops[stop], at) <= ACCESS_REACH_M:
            found[id].add(n)
    for trail in trails:
        if _walks_to(walks, trail.points[0], tree):
            found[trail.id].add(0)
            if trail.points[0] == trail.points[-1]:
                found[trail.id].add(len(trail.points) - 1)
    return {id: at for id, at in found.items() if at}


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


def _hikes_of(map_file: Path, trails: list[Trail]) -> list[Hike]:
    lines = [LineString(trail.points) for trail in trails]
    tree = shapely.STRtree(lines)
    usable = [line for line, trail in zip(lines, trails) if trail.usable]
    west, south, east, north = shapely.total_bounds(usable)
    squares: dict[tuple[int, int], list[Goal]] = defaultdict(list)
    for goal in _goals(map_file):
        lon, lat = goal.at
        if west - AROUND_TILE <= lon <= east + AROUND_TILE and (
            south - AROUND_TILE <= lat <= north + AROUND_TILE
        ):
            squares[(math.floor(lon / TILE), math.floor(lat / TILE))].append(goal)
    parkings = osm_files.parkings_of(map_file)
    found = []
    for (x, y), goals in sorted(squares.items()):
        around = box(x * TILE, y * TILE, (x + 1) * TILE, (y + 1) * TILE)
        around = around.buffer(AROUND_TILE, join_style="mitre")
        numbers = sorted(int(i) for i in tree.query(around, "intersects"))
        here = [trails[i] for i in numbers]
        if not any(trail.usable for trail in here):
            continue
        # A long trail can be set out on far from the place
        corridors = [
            lines[i].simplify(0.001).buffer(0.01) for i in numbers if trails[i].usable
        ]
        starting = shapely.STRtree(
            shapely.points([t.points[0] for t in here if t.usable])
        )
        ways, roads, walks = [], [], []
        for way in osm_files.ways_within(map_file, [around, *corridors]):
            tags = way.tags
            if osm_files._is_road(tags):
                roads.append(way.line)
            if not osm_files.is_walked(tags):
                continue
            geometry = [{"lon": lon, "lat": lat} for lon, lat in way.coords]
            element = {"id": way.id, "tags": tags, "geometry": geometry}
            if (
                osm_files.is_link(tags)
                and is_for_hikers(tags)
                and way.line.intersects(around)
            ):
                ways.append({"type": "way", **element})
            # Within reach of where a trail starts, in degrees and to spare
            if len(starting.query(way.line, "dwithin", 0.02)):
                walks.append(element)
        nodes = [{"lon": g.at[0], "lat": g.at[1]} for g in goals]
        starts = find_starts(
            [t for t in here if t.usable], roads, parkings, _Paths(walks)
        )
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
    for point in session.exec(
        select(TrailPoint).where(TrailPoint.route_id == base.id)
    ).all():
        along = hike.along(point.distance_m)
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
    # Trails of other parks are still there, so that no hike is added beside one
    stmt = select(
        CanonicalRoute.id,
        CanonicalRoute.name,
        CanonicalRoute.geometry,
        CanonicalRoute.area,
    ).where(
        CanonicalRoute.parent_id.is_(None),
        CanonicalRoute.is_inactive.is_not(True),
        CanonicalRoute.id.not_in(
            select(TrailEnd.route_id).where(TrailEnd.status == "ended")
        ),
    )
    if area:
        # Only those around the park, as all of them at once take gigabytes
        around = (
            select(
                func.ST_SetSRID(
                    func.ST_Expand(
                        func.ST_Extent(CanonicalRoute.geometry), AROUND_TILE
                    ),
                    4326,
                )
            )
            .where(CanonicalRoute.area == area)
            .scalar_subquery()
        )
        stmt = stmt.where(func.ST_Intersects(CanonicalRoute.geometry, around))
    # Not the hikes this adds, which a dry run wouldn't have either
    last = session.exec(select(func.max(CanonicalRoute.id))).one()
    stmt = stmt.where(CanonicalRoute.id <= (last or 0))
    found: list[Hike] = []
    taken: list[Hike] = []
    outlines = osm_files.MAPS.glob(f"*{osm_files.OUTLINE_SUFFIX}")
    files = [(o, o.with_name(o.stem + osm_files.MAP_SUFFIX)) for o in outlines]
    files = [(o, f) for o, f in files if f.exists()]
    done: set[int] = set()  # Trails a smaller file has already taken
    for outline, map_file in sorted(files, key=lambda pair: pair[1].stat().st_size):
        covered = osm_files.read_outline(outline)
        shapely.prepare(covered)
        # A file's trails at a time, for the same reason
        within = func.ST_MakeEnvelope(*covered.bounds, 4326)
        rows = session.exec(
            stmt.where(func.ST_Intersects(CanonicalRoute.geometry, within)).order_by(
                CanonicalRoute.id
            )
        ).all()
        session.commit()  # Holds nothing in the database during the slow part
        here = []
        for row in rows:
            if row.id in done:
                continue
            line = to_shape(row.geometry)
            if covered.covers(line):
                points = [p[:2] for p in line.coords]
                usable = not area or row.area == area
                here.append(Trail(row.id, row.name, points, usable))
                done.add(row.id)
        if not any(trail.usable for trail in here):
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
