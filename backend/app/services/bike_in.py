"""
How far it is to ride to a trail that cars can't get to, such as one whose road was
closed to them past a washout: along roads and tracks closed to motor vehicles and not
to bikes. Kept apart from the trail's length, which is the walk.
"""

import heapq
import math
from collections.abc import Sequence
from pathlib import Path
from typing import Optional

import numpy as np
import shapely
from geoalchemy2.shape import to_shape
from shapely.geometry import LineString, box
from sqlmodel import Session, func, select

from app.models.models import CanonicalRoute
from app.services import osm_files
from app.services.trail_line import METERS_PER_DEGREE

Spot = tuple[float, float]

# A way to a trail within this of it reaches it, in metres
REACH_M = 75.0
# Shorter than this is walked, and longer is not a ride to a hike
MIN_M = 3_000.0
MAX_M = 20_000.0
# Degrees east or north: how far from a trail's ends the ways are read
AROUND = 0.27
# Degrees: how far apart the spots along a way are, under 60 m
STEP = 0.0005
BIKES = ("yes", "designated", "permissive")
# A footpath from a car this long, or as long as the ride, is how people go instead
ON_FOOT_M = 5_000.0
# A trail with this much of it along closed roads is walked from where they begin
ON_ROAD = 0.5
# This near a spot on a road is on it, in metres
ON_M = 35.0
FOOT_KINDS = ("path", "footway", "steps", "bridleway")
# Degrees: trails are looked at this many at a time, to hold fewer ways at once
TILE = 0.25


def _metres(a: Spot, b: Spot) -> float:
    east = (a[0] - b[0]) * math.cos(math.radians(a[1]))
    return math.hypot(east, a[1] - b[1]) * METERS_PER_DEGREE


def is_open_to_cars(tags) -> bool:
    """A road people drive, or a track nothing says is closed."""
    if tags.get("highway") == "track":
        closed = any(
            tags.get(key) in osm_files.NO_ENTRY for key in osm_files.DRIVING_TAGS
        )
        return tags.get("motorcar") == "yes" or not closed
    return osm_files._is_road(tags)


def is_ridden(tags) -> bool:
    """A road or track closed to motor vehicles that bikes can go on."""
    if tags.get("highway") not in (*osm_files.ROAD_KINDS, "track"):
        return False
    if is_open_to_cars(tags) or tags.get("bicycle") in osm_files.NO_ENTRY:
        return False
    # Closed to everyone, unless bikes are said to be let by
    closed = {tags.get("access"), tags.get("vehicle")} & set(osm_files.NO_ENTRY)
    return not closed or tags.get("bicycle") in BIKES


class _Ways:
    """The ridden ways and open tracks, and where roads and parking meet them."""

    def __init__(self) -> None:
        self.steps: dict[Spot, dict[Spot, float]] = {}
        self.drivable: dict[Spot, set[Spot]] = {}  # Steps along open tracks
        self.cars: set[Spot] = set()
        self.paths: dict[Spot, dict[Spot, float]] = {}  # Footpaths, for walkers only

    def add(self, coords: Sequence[Spot], ridden: bool) -> None:
        line = [tuple(p) for p in shapely.segmentize(LineString(coords), STEP).coords]
        for a, b in zip(line, line[1:]):
            far = _metres(a, b)
            for here, there in ((a, b), (b, a)):
                self.steps.setdefault(here, {})[there] = far
                if not ridden:
                    self.drivable.setdefault(here, set()).add(there)

    def add_path(self, coords: Sequence[Spot]) -> None:
        line = [tuple(p) for p in coords]
        for a, b in zip(line, line[1:]):
            far = _metres(a, b)
            self.paths.setdefault(a, {})[b] = self.paths.setdefault(b, {})[a] = far

    def on_foot(self, limit_m: float) -> dict[Spot, float]:
        """How far each spot is from a car by footpaths."""
        cost = {spot: 0.0 for spot in self.paths if spot in self.cars}
        queue = [(0.0, spot) for spot in cost]
        heapq.heapify(queue)
        while queue:
            so_far, here = heapq.heappop(queue)
            if so_far > cost[here]:
                continue
            for other, step in self.paths[here].items():
                further = so_far + step
                if further <= limit_m and further < cost.get(other, math.inf):
                    cost[other] = further
                    heapq.heappush(queue, (further, other))
        return cost

    def drive(self) -> None:
        """
        A car goes on from the roads along open tracks. One past a closed way is no
        use to it, and is ridden like the rest.
        """
        queue = list(self.cars)
        while queue:
            for other in self.drivable.get(queue.pop(), ()):
                if other not in self.cars:
                    self.cars.add(other)
                    queue.append(other)

    def rides(self) -> dict[Spot, float]:
        """The shortest ride to each spot from where a car can be."""
        cost = {spot: 0.0 for spot in self.steps if spot in self.cars}
        queue = [(0.0, spot) for spot in cost]
        heapq.heapify(queue)
        while queue:
            so_far, here = heapq.heappop(queue)
            if so_far > cost[here]:
                continue
            for other, step in self.steps[here].items():
                further = so_far + step
                if further <= MAX_M and further < cost.get(other, math.inf):
                    cost[other] = further
                    heapq.heappush(queue, (further, other))
        return cost


def _flat(points: Sequence[Spot], latitude: float) -> np.ndarray:
    scale = np.array([math.cos(math.radians(latitude)), 1.0]) * METERS_PER_DEGREE
    return np.asarray(points) * scale


def find_bike_ins(
    map_file: Path,
    trails: dict[int, list[Spot]],
    min_m: float = MIN_M,
    on_foot_m: float = ON_FOOT_M,
) -> dict[int, tuple[float, int]]:
    """
    For each trail no car can get to, how far the ride to it is, and which of its
    points the ride ends at. `trails` are their points by their id.
    """
    if not trails:
        return {}
    ids = list(trails)
    latitude = trails[ids[0]][0][1]
    points = [p for id in ids for p in trails[id]]
    owner = [id for id in ids for _ in trails[id]]
    tree = shapely.STRtree(shapely.points(_flat(points, latitude)))
    ways = _Ways()
    driven: set[int] = set()  # Trails a car gets to
    roads: list[np.ndarray] = []
    # A degree of longitude is shorter the further north
    across = AROUND / math.cos(math.radians(latitude))
    around = shapely.union_all(
        [
            box(x - across, y - AROUND, x + across, y + AROUND)
            for id in ids
            for x, y in (trails[id][0], trails[id][-1])
        ]
    )
    for way in osm_files.ways_within(map_file, [around]):
        tags, coords = way.tags, way.coords
        if len(coords) < 2:
            continue
        if is_ridden(tags):
            ways.add(coords, True)
        elif (
            tags.get("highway") == "track"
            and tags.get("bicycle") != "no"
            and is_open_to_cars(tags)
        ):
            ways.add(coords, False)
        elif osm_files._is_road(tags):
            roads.append(np.asarray(coords))
            line = LineString(_flat(coords, latitude))
            hits = tree.query(line, "dwithin", distance=REACH_M)
            driven.update(owner[i] for i in hits)
        elif tags.get("highway") in FOOT_KINDS and osm_files._is_open_on_foot(tags):
            ways.add_path(coords)
    for road in roads:
        ways.cars.update(
            spot
            for spot in map(tuple, road.tolist())
            if spot in ways.steps or spot in ways.paths
        )
    ways.drive()
    spots = list(ways.steps)
    if not spots:
        return {}
    graph = shapely.STRtree(shapely.points(_flat(spots, latitude)))
    # Parking says a car gets there, unless it is on a track or a closed road: then
    # the ride tells, as such parking can be behind a gate
    parkings = osm_files.parkings_of(map_file)
    if parkings:
        flat = shapely.points(_flat(parkings, latitude))
        on_ways = set(graph.query(flat, "dwithin", distance=REACH_M)[0].tolist())
        by_road = [at for i, at in enumerate(flat) if i not in on_ways]
        driven.update(
            owner[i]
            for i in tree.query(
                np.array(by_road, dtype=object), "dwithin", distance=REACH_M
            )[1]
        )
    rides = ways.rides()
    walked = ways.on_foot(MAX_M)
    walkers = list(walked)
    on_foot = shapely.STRtree(shapely.points(_flat(walkers or [(0, 0)], latitude)))
    found = {}
    for id in ids:
        if id in driven:
            continue
        line = trails[id]
        best: Optional[tuple[float, int]] = None
        for end in {0, len(line) - 1}:
            at = shapely.points(_flat([line[end]], latitude))[0]
            close = graph.query(at, "dwithin", distance=REACH_M)
            reached = [rides[spots[i]] for i in close if spots[i] in rides]
            ride = min(reached, default=None)
            if ride is not None and (best is None or ride < best[0]):
                best = (ride, end)
        if not best or best[0] < min_m:
            continue
        # One that is itself the closed road is walked from where that begins
        # Evenly by length, however closely parts of it are drawn
        flat = LineString(_flat(line, latitude))
        count = int(flat.length // ON_M) + 2
        along = shapely.line_interpolate_point(flat, np.linspace(0, flat.length, count))
        on_road = len(set(graph.query(along, "dwithin", distance=ON_M)[0].tolist()))
        if on_road >= ON_ROAD * len(along):
            continue
        reach = max(on_foot_m, best[0]) if on_foot_m >= ON_FOOT_M else on_foot_m
        if walkers:
            near = on_foot.query(along, "dwithin", distance=REACH_M)[1]
            if any(walked[walkers[i]] <= reach for i in near):
                continue
        found[id] = best
    return found


def set_bike_ins(
    map_file: Path, bbox: str, session: Session, dry_run: bool = False
) -> list[tuple[CanonicalRoute, Optional[float]]]:
    """
    For the trails in a box. Returns those whose ride changed, with the new one.
    """
    south, west, north, east = (float(value) for value in bbox.split(","))
    inside = func.ST_MakeEnvelope(west, south, east, north, 4326)
    rows = session.exec(
        select(CanonicalRoute).where(
            CanonicalRoute.parent_id.is_(None),
            CanonicalRoute.is_inactive.is_not(True),
            func.ST_Intersects(CanonicalRoute.geometry, inside),
        )
    ).all()
    lines = {r.id: [p[:2] for p in to_shape(r.geometry).coords] for r in rows}
    tiles: dict[tuple[int, int], dict] = {}
    for id, line in lines.items():
        lon, lat = line[0]
        key = (math.floor(lon / TILE), math.floor(lat / TILE))
        tiles.setdefault(key, {})[id] = line
    found = {}
    for _, here in sorted(tiles.items()):
        found |= find_bike_ins(map_file, here)
    changed = []
    for row in rows:
        ride = round(found[row.id][0]) if row.id in found else None
        if ride != row.bike_in_m:
            changed.append((row, ride))
            if not dry_run:
                row.bike_in_m = ride
                session.add(row)
    return changed
