"""
How far it is to ride to a trail that cars can't get to, such as one whose road was
closed to them past a washout: along roads and tracks closed to motor vehicles and not
to bikes. Kept apart from the trail's length, which is the walk.
"""

import heapq
import math
from collections.abc import Collection, Sequence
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
MIN_M = 1_000.0
MAX_M = 20_000.0
# Degrees east or north: how far from a trail's ends the ways are read
AROUND = 0.27
# Degrees: how far apart the spots along a way are, under 60 m
STEP = 0.0005
BIKES = ("yes", "designated", "permissive")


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
        self.ridden: set[Spot] = set()
        self.cars: set[Spot] = set()

    def add(self, coords: Sequence[Spot], ridden: bool) -> None:
        line = [tuple(p) for p in shapely.segmentize(LineString(coords), STEP).coords]
        for a, b in zip(line, line[1:]):
            cost = _metres(a, b) if ridden else 0.0
            for here, there in ((a, b), (b, a)):
                known = self.steps.setdefault(here, {})
                known[there] = min(cost, known.get(there, math.inf))
        if ridden:
            self.ridden.update(line)

    def ride(self, starts: Collection[Spot]) -> Optional[float]:
        """The shortest ride from where a car can be to any of these spots."""
        cost = {spot: 0.0 for spot in starts}
        queue = [(0.0, spot) for spot in cost]
        heapq.heapify(queue)
        while queue:
            so_far, here = heapq.heappop(queue)
            if here in self.cars:
                return so_far
            if so_far > cost[here]:
                continue
            for other, step in self.steps.get(here, {}).items():
                further = so_far + step
                if further <= MAX_M and further < cost.get(other, math.inf):
                    cost[other] = further
                    heapq.heappush(queue, (further, other))
        return None


def _flat(points: Sequence[Spot], latitude: float) -> np.ndarray:
    scale = np.array([math.cos(math.radians(latitude)), 1.0]) * METERS_PER_DEGREE
    return np.asarray(points) * scale


def find_bike_ins(
    map_file: Path, trails: dict[int, list[Spot]]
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
    around = shapely.union_all(
        [
            box(x - AROUND, y - AROUND, x + AROUND, y + AROUND)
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
        elif tags.get("highway") == "track" and is_open_to_cars(tags):
            ways.add(coords, False)
        elif osm_files._is_road(tags):
            roads.append(np.asarray(coords))
            line = LineString(_flat(coords, latitude))
            hits = tree.query(line, "dwithin", distance=REACH_M)
            driven.update(owner[i] for i in hits)
    for road in roads:
        ways.cars.update(
            spot for spot in map(tuple, road.tolist()) if spot in ways.steps
        )
    parkings = osm_files.parkings_of(map_file)
    if parkings:
        parked = shapely.STRtree(shapely.points(_flat(parkings, latitude)))
        driven.update(
            owner[i]
            for i in tree.query(parked.geometries, "dwithin", distance=REACH_M)[1]
        )
        # Parking beside a closed road is no help to a driver
        open_only = [s for s in ways.steps if s not in ways.ridden]
        if open_only:
            near = parked.query(
                shapely.points(_flat(open_only, latitude)),
                "dwithin",
                distance=REACH_M,
            )[0]
            ways.cars.update(open_only[i] for i in near)

    spots = list(ways.steps)
    if not spots:
        return {}
    graph = shapely.STRtree(shapely.points(_flat(spots, latitude)))
    found = {}
    for id in ids:
        if id in driven:
            continue
        line = trails[id]
        best: Optional[tuple[float, int]] = None
        for end in {0, len(line) - 1}:
            at = shapely.points(_flat([line[end]], latitude))[0]
            close = graph.query(at, "dwithin", distance=REACH_M)
            ride = ways.ride([spots[i] for i in close])
            if ride is not None and (best is None or ride < best[0]):
                best = (ride, end)
        if best and best[0] >= MIN_M:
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
    found = find_bike_ins(map_file, lines)
    changed = []
    for row in rows:
        ride = round(found[row.id][0]) if row.id in found else None
        if ride != row.bike_in_m:
            changed.append((row, ride))
            if not dry_run:
                row.bike_in_m = ride
                session.add(row)
    return changed
