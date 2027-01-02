"""
Adds the hike to a peak, viewpoint or waterfall that is a real walk off a trail, such as
"West Baldy via Baldy Bowl Trail": along the trail to where a path without a name leaves
it, then that path. The hike sets out from wherever makes it shortest: a road or parking
beside the trail, or a walk from one to it, which counts in the hike. A place can have
more than one hike, each over mostly other ground. The trail itself stays as it is.

A place nearer to a trail than that is on the way, and search finds it by that trail.
"""

import heapq
import logging
import math
from collections import defaultdict
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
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
from app.services.bike_in import find_bike_ins
from app.services.approaches import ACCESS_REACH_M
from app.services.last_stretch import _is_named_after
from app.services.place_trails import (
    AT_PLACE_M,
    MAX_WAY_M,
    REACHED_M,
    _metres,
    _near_any,
    _Paths,
    is_for_hikers,
    is_goal,
    near_m,
)
from app.services.osm_lines import MIN_TRAIL_M
from app.services.trail_line import (
    METERS_PER_DEGREE,
    SAME_PATH_M,
    TrailLine,
    geodesic_length,
    in_metres,
)
from app.services.trail_names import have_same_name, without_via

logger = logging.getLogger(__name__)

# A place this short a walk from a trail, about 300 ft, is on the way past it
ON_THE_WAY_M = 90.0
# A place that a trail passes close by, but is a long walk from, is up a cliff or across
# a river from it
MAX_PAST_M = 300.0
# The longest walk from a road or parking to where a hike joins its trail
WALK_IN_M = 2_000.0
# A walk in is taken over the same distance on the trail only if it saves this much
WALK_COST = 1.02
# Spots looked at together for a road or parking beside them
CHUNK = 100_000
# In metres: the shortest ride that gives a trail its start, and the walk that spares it
START_RIDE_M = 1_000.0
START_WALK_M = 2_000.0
# Hikes to one place: at most this many, none this many times the shortest, and each
# with less than this share of it along another
MAX_ROUTES = 3
LONGEST = 3.0
SHARED_SHARE = 0.5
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
    points: list[Spot]  # From the car to the place
    # Where along the base trail it sets out and leaves it
    from_m: float
    to_m: float
    forward: bool = True  # The way the trail goes, or back along it
    round_m: float = 0.0  # How far round the base is, if it ends where it starts
    walk_in_m: float = 0.0  # From the car to the base trail
    bike_in_m: Optional[float] = None  # Ridden first, where cars can't go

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
    The shortest way to a place along the paths from each spot where they leave a trail,
    each from the trail on. With how far each is, the nearest first.
    """
    cost, next_to, queue = {spot: 0.0}, {}, [(0.0, spot)]
    found: list[tuple[float, list[Spot]]] = []
    while queue:
        so_far, here = heapq.heappop(queue)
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


def walk_steps(
    lines: Iterable[Sequence[Spot]],
) -> dict[Spot, list[tuple[Spot, float]]]:
    """
    From each spot on these ways, where a step leads and how far. Only that, as the
    walkable ways around a city's trails are very many.
    """
    spots: dict[Spot, Spot] = {}
    steps: dict[Spot, list[tuple[Spot, float]]] = defaultdict(list)
    for line in lines:
        line = [spots.setdefault(spot, spot) for spot in line]
        for a, b in zip(line, line[1:]):
            far = _metres(a, b)
            steps[a].append((b, far))
            steps[b].append((a, far))
    return steps


def _walk(came: Mapping[Spot, Spot], to: Spot) -> list[Spot]:
    """The way from the car to a spot, short of the spot itself."""
    way = []
    while to in came:
        to = came[to]
        way.append(to)
    return way[::-1]


def _hike(
    goal: Goal,
    trail: Trail,
    way: list[Spot],
    along_m: np.ndarray,
    starts: Mapping[int, float],
    came: Mapping[Spot, Spot],
) -> Hike:
    """From the car, along the trail to where the way leaves it, and then that."""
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

    def cost(start: int) -> tuple[float, float, int]:
        walk = starts[start]
        return to_junction(start)[0] + walk * WALK_COST, walk, start

    start = min(starts, key=cost)
    forward = to_junction(start)[1]
    step = 1 if forward else -1
    if closed:
        ring = trail.points[:-1]
        count = (step * (junction - start)) % len(ring) + 1
        along = [ring[(start + step * n) % len(ring)] for n in range(count)]
    else:
        along = [trail.points[n] for n in range(start, junction + step, step)]
    walk_in = _walk(came, trail.points[start]) if starts[start] else []
    return Hike(
        goal,
        trail,
        [*walk_in, *along, *way[1:]],
        float(along_m[start]),
        float(along_m[junction]),
        forward,
        round_m,
        geodesic_length([*walk_in, trail.points[start]]) if walk_in else 0.0,
    )


def _is_same_ground(points: list[Spot], other: list[Spot]) -> bool:
    """Whether either of two hikes goes mostly along the other."""
    latitude = points[0][1]
    lines = [in_metres(LineString(line), latitude) for line in (points, other)]
    return any(
        a.intersection(b.buffer(SAME_PATH_M)).length >= SHARED_SHARE * a.length
        for a, b in (lines, lines[::-1])
    )


def _apart_routes(hikes: list[tuple[float, int, Hike]]) -> list[Hike]:
    """The shortest, and the others that are other ways up."""
    kept: list[Hike] = []
    shortest = math.inf
    for length, _, hike in sorted(hikes, key=lambda h: h[:2]):
        if len(kept) == MAX_ROUTES or length > LONGEST * shortest:
            break
        if all(
            hike.name != other.name and not _is_same_ground(hike.points, other.points)
            for other in kept
        ):
            shortest = min(shortest, length)
            kept.append(hike)
    return kept


def find_hikes(
    goals: Sequence[Goal],
    paths: _Paths,
    trails: Sequence[Trail],
    starts: Mapping[int, Mapping[int, float]],
    came: Optional[Mapping[Spot, Spot]] = None,
) -> list[Hike]:
    """`starts` and `came` are as find_starts gives them."""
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
        ways: dict[Spot, tuple[float, list[Spot]]] = {}
        for spot in paths.near(goal.at):
            for length, way in _ways_off(paths, spot, on_any, ending):
                if length < ways.get(way[0], (math.inf,))[0]:
                    ways[way[0]] = (length, way)
        if not ways:
            continue
        nearest = min(length for length, _ in ways.values())
        if nearest <= ON_THE_WAY_M:
            continue
        if nearest > MAX_PAST_M and near(goal.at, REACHED_M) - ending:
            continue
        hikes = []
        for length, way in ways.values():
            for i in on_any[way[0]]:
                trail = trails[i]
                # A trail named after the place is the one to it, though it stops short
                if i in ending or _is_named_after(trail.name, goal.name):
                    continue
                hike = _hike(goal, trail, way, at_m(i), starts[trail.id], came or {})
                total = hike.walk_in_m + hike.base_m + length
                if total >= MIN_TRAIL_M:
                    hikes.append((total, trail.id, hike))
        found += _apart_routes(hikes)
    return found


def find_starts(
    trails: Sequence[Trail],
    roads: Sequence[LineString],
    parkings: Sequence[Spot],
    walks: Mapping[Spot, Sequence[tuple[Spot, float]]],
) -> tuple[dict[int, dict[int, float]], dict[Spot, Spot]]:
    """
    For each trail by its id, the points a hike can join it at, and how far the walk to
    each is from a road or parking. With the step back towards the car from each spot
    walked to. `walks` are the ways people can walk, as walk_steps gives them.
    """
    stops = [*roads, *(Point(at) for at in parkings)]
    if not stops or not trails:
        return {}, {}
    # Flat metres, near enough over the small area these are
    latitude = trails[0].points[0][1]
    scale = np.array([math.cos(math.radians(latitude)), 1.0]) * METERS_PER_DEGREE
    tree = shapely.STRtree(
        shapely.transform(np.array(stops, dtype=object), lambda p: p * scale)
    )

    def by_a_stop(spots: Sequence[Spot]) -> np.ndarray:
        near = np.zeros(len(spots), dtype=bool)
        if spots:
            flat = shapely.points(np.array(spots) * scale)
            near[tree.query(flat, "dwithin", distance=ACCESS_REACH_M)[0]] = True
        return near

    nodes = list(walks)
    cost = {}
    for first in range(0, len(nodes), CHUNK):
        some = nodes[first : first + CHUNK]
        cost.update({node: 0.0 for node, near in zip(some, by_a_stop(some)) if near})
    came: dict[Spot, Spot] = {}
    queue = [(0.0, node) for node in cost]
    heapq.heapify(queue)
    while queue:
        so_far, here = heapq.heappop(queue)
        if so_far > cost[here]:
            continue
        for other, step in walks.get(here, ()):
            further = so_far + step
            if further <= WALK_IN_M and further < cost.get(other, math.inf):
                cost[other], came[other] = further, here
                heapq.heappush(queue, (further, other))

    # A trail's line can end a little off the map's ways, as an agency's does
    reached = list(cost)
    near_reached = shapely.STRtree(
        shapely.points(np.array(reached or [(0, 0)]) * scale)
    )
    for trail in trails:
        for end in (trail.points[0], trail.points[-1]):
            if end in cost or not reached:
                continue
            at = shapely.Point(np.array(end) * scale)
            close = near_reached.query(at, "dwithin", distance=AT_PLACE_M)
            steps = [
                (cost[reached[i]] + _metres(reached[i], end), reached[i]) for i in close
            ]
            if steps and (best := min(steps))[0] <= WALK_IN_M:
                cost[end], came[end] = best

    found: dict[int, dict[int, float]] = {}
    for trail in trails:
        at_stop = by_a_stop(trail.points)
        starts = {
            n: 0.0 if at_stop[n] else cost[point]
            for n, point in enumerate(trail.points)
            if at_stop[n] or point in cost
        }
        if starts:
            found[trail.id] = starts
    return found, came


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
        # A long trail can be set out on far from the place, and a walk to it starts
        # this far off it at most. In degrees east, which are the shorter
        reach = _degrees(WALK_IN_M, around.bounds[3])
        corridors = [
            lines[i].simplify(0.001).buffer(reach) for i in numbers if trails[i].usable
        ]
        by_trail = shapely.STRtree([lines[i] for i in numbers if trails[i].usable])
        ways, roads, walks = [], [], []
        for way in osm_files.ways_within(map_file, [around, *corridors]):
            tags = way.tags
            if osm_files._is_road(tags):
                roads.append(way.line)
            # A named path can be closed to people on foot
            if not (osm_files.is_walked(tags) and osm_files._is_open_on_foot(tags)):
                continue
            if len(by_trail.query(way.line, "dwithin", reach)):
                walks.append(way.coords)
            if (
                osm_files.is_link(tags)
                and is_for_hikers(tags)
                and way.line.intersects(around)
            ):
                geometry = [{"lon": lon, "lat": lat} for lon, lat in way.coords]
                element = {"type": "way", "id": way.id, "tags": tags}
                ways.append({**element, "geometry": geometry})
        nodes = [{"lon": g.at[0], "lat": g.at[1]} for g in goals]
        usable_here = [t for t in here if t.usable]
        steps = walk_steps(walks)
        del walks
        starts, came = find_starts(usable_here, roads, parkings, steps)
        del steps
        # One no car gets to is set out on from where a ride ends, whatever parking
        # is mapped by it
        # For a start, a short ride counts: it is where a walk in would not reach
        rides = find_bike_ins(
            map_file,
            {t.id: t.points for t in usable_here},
            min_m=START_RIDE_M,
            on_foot_m=START_WALK_M,
        )
        starts |= {id: {point: 0.0} for id, (_, point) in rides.items()}
        paths = _Paths(_near_any(ways, nodes))
        for hike in find_hikes(goals, paths, here, starts, came):
            if hike.base.id in rides:
                hike = replace(hike, bike_in_m=round(rides[hike.base.id][0]))
            found.append(hike)
    return found


def _is_added(hike: Hike, session: Session) -> bool:
    """
    Whether a hike to the place over mostly this ground is there already, or as many
    hikes to it as there can be.
    """
    lon, lat = hike.goal.at
    by_it = func.ST_MakeEnvelope(
        lon - 0.001, lat - 0.001, lon + 0.001, lat + 0.001, 4326
    )
    named = select(CanonicalRoute).where(
        CanonicalRoute.name.contains(" via "),
        CanonicalRoute.parent_id.is_(None),  # A part of a hike is no hike
        func.ST_Intersects(CanonicalRoute.geometry, by_it),
    )
    there = [
        coords
        for route in session.exec(named).all()
        # However the place's name was spelled then
        if have_same_name(route.name.split(" via ")[0], hike.goal.name)
        for coords in [[p[:2] for p in to_shape(route.geometry).coords]]
        if any(
            geodesic_length([end, hike.goal.at]) <= AT_PLACE_M
            for end in (coords[0], coords[-1])
        )
    ]
    return len(there) >= MAX_ROUTES or any(
        _is_same_ground(hike.points, coords) for coords in there
    )


def _added_before(session: Session) -> set[int]:
    """
    Hikes to places that were added here. Others aren't built on them, or names would
    pile up.
    """
    return set(
        session.exec(
            select(CanonicalRoute.id)
            .join(TrailPoint, TrailPoint.route_id == CanonicalRoute.id)
            .where(
                CanonicalRoute.osm_id.is_(None),
                func.starts_with(CanonicalRoute.name, TrailPoint.name.concat(" via ")),
                TrailPoint.distance_m >= CanonicalRoute.length_m - AT_PLACE_M,
            )
        ).all()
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
        bike_in_m=hike.bike_in_m,
        area=base.area,
        rating_sigma=settings.RANKING_INITIAL_SIGMA,
    )
    session.add(added)
    session.flush()
    for point in session.exec(
        select(TrailPoint).where(TrailPoint.route_id == base.id)
    ).all():
        on_base = hike.along(point.distance_m)
        along = hike.walk_in_m + on_base
        # The place may be on the base already, as search found it there
        if 0 <= on_base <= hike.base_m and not have_same_name(
            point.name, hike.goal.name
        ):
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
    made = _added_before(session)
    found: list[Hike] = []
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
            line = to_shape(row.geometry)
            if covered.covers(line):
                points = [p[:2] for p in line.coords]
                # One that an earlier map took, or that this added, only counts as there
                usable = (
                    row.id not in done
                    and row.id not in made
                    and (not area or row.area == area)
                )
                here.append(Trail(row.id, row.name, points, usable))
        if not any(trail.usable for trail in here):
            continue
        try:
            hikes = _hikes_of(map_file, here)
        except osm_files.MapFileError as e:
            logger.error(e)
            continue
        done |= {trail.id for trail in here}
        for hike in hikes:
            # A place can be mapped twice, as a peak and as a viewpoint
            others = [
                other
                for other in found
                if have_same_name(hike.goal.name, other.goal.name)
                and geodesic_length([hike.goal.at, other.goal.at]) <= REACHED_M
            ]
            if (
                len(others) >= MAX_ROUTES
                or any(_is_same_ground(hike.points, o.points) for o in others)
                or _is_added(hike, session)
            ):
                continue
            if dry_run or _save(hike, session):
                found.append(hike)
            session.commit()
    return found
