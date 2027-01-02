"""
The ways to a place, such as a summit, from wherever people set out for it: along every
path they can walk, named or not. Where cars can't get near, from where a bike ride
along closed roads ends.

It searches outward from the place and stops at each place to set out, so what it finds
are different ways up and not the same one begun further back.
"""

import heapq
import math
from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Optional

import numpy as np
import shapely
from shapely.geometry import LineString

from app.services import osm_files
from app.services.bike_in import BIKES, is_open_to_cars, is_ridden
from app.services.trail_line import METERS_PER_DEGREE

Spot = tuple[float, float]

# How near a path must come to a place to be the way to it, in metres
TO_PLACE_M = 90.0
# Parking this near a path is where it is set out on
PARKED_M = 75.0
# The longest walk to a place, one way
MAX_WALK_M = 30_000.0
# Ways to one place: at most this many, none this many times the best, each with less
# than this share of its length along another
MAX_ROUTES = 4
LONGEST = 2.6
SHARED_SHARE = 0.6
# Searches for one place, each steering off the ground the ones before found
SEARCHES = 6
PENALTY = 1.7
# SAC grades that take hands, ropes or finding the way
TECHNICAL = ("alpine_hiking", "demanding_alpine_hiking", "difficult_alpine_hiking")
# How much of a metre walked a metre ridden is worth, to tell which way is less work
RIDE_WORTH = 0.6
# A closed road shorter than this is just walked
RIDE_MIN_M = 3_000.0
# Nobody rides to somewhere a footpath from a car this long reaches
ON_FOOT_M = 5_000.0
# In metres: the spacing of the points along a way, so that junctions and parking are met
STEP_DEGREES = 0.0005
HARD_TO_SEE = ("bad", "horrible", "no")


@dataclass(slots=True)  # There are millions of them around a city
class Edge:
    metres: float
    cost: float  # Metres, longer for what people would rather not walk
    name: str
    on_road: bool  # A road or track closed to cars
    technical: bool = False


@dataclass
class Route:
    points: list[Spot]  # From where people set out to the place
    walk_m: float
    ride_m: float
    names: dict[str, float]  # Metres on each named way
    technical_m: float = 0.0  # Metres that take hands, ropes or finding the way

    @property
    def via(self) -> str:
        """The named way that most of it goes along."""
        return max(self.names, key=self.names.get) if self.names else ""

    @property
    def effort(self) -> float:
        return self.walk_m + self.ride_m * RIDE_WORTH

    @property
    def is_technical(self) -> bool:
        return self.technical_m > 100


def metres(a: Spot, b: Spot) -> float:
    east = (a[0] - b[0]) * math.cos(math.radians(a[1]))
    return math.hypot(east, a[1] - b[1]) * METERS_PER_DEGREE


def _is_public_road(tags) -> bool:
    """One a car is on without a second thought."""
    if tags.get("highway") == "track":
        drivable = tags.get("tracktype") in ("grade1", "grade2")
        closed = any(
            tags.get(key) in osm_files.NO_ENTRY for key in osm_files.DRIVING_TAGS
        )
        return drivable and not closed
    return osm_files._is_road(tags)


def _factor(tags) -> float:
    if tags.get("sac_scale") in TECHNICAL[1:]:
        return 2.5
    if tags.get("informal") == "yes" or tags.get("trail_visibility") in HARD_TO_SEE:
        return 1.5
    if tags.get("sac_scale") == TECHNICAL[0]:
        return 1.3
    return 1.0 if "name" in tags else 1.1


class Network:
    def __init__(self) -> None:
        self.walk: dict[Spot, dict[Spot, Edge]] = defaultdict(dict)
        self.ride: dict[Spot, dict[Spot, float]] = defaultdict(dict)
        self.cars: set[Spot] = set()
        # Steps along tracks fit for a car, which it still has to get to
        self.tracks: dict[Spot, set[Spot]] = defaultdict(set)
        # Steps along roads and tracks shut to cars
        self.gated: set[frozenset[Spot]] = set()
        self.rides: dict[Spot, float] = {}  # How far a ride past a gate is
        self.on_foot: dict[Spot, float] = {}  # How far a footpath from a car is

    def add(self, tags, coords: Sequence[Spot]) -> None:
        # Pavements beside streets aren't hikes, and in a city they are most paths
        if len(coords) < 2 or tags.get("footway") in ("sidewalk", "crossing"):
            return
        road = tags.get("highway") in (*osm_files.ROAD_KINDS, "track")
        public = road and _is_public_road(tags)
        # A gate shut to everyone but bikes lets walkers by; private land doesn't
        by_bike = tags.get("access") != "private" and tags.get("bicycle") in BIKES
        walked = (
            (osm_files.is_walked(tags) or tags.get("highway") == "track")
            and (osm_files._is_open_on_foot(tags) or by_bike)
            and tags.get("foot") not in osm_files.NO_ENTRY
            # Streets are not walked; a good track is, though cars use it too
            and (not public or tags.get("highway") == "track")
        )
        if not (walked or public or is_ridden(tags)):
            return
        line = [
            tuple(p)
            for p in shapely.segmentize(LineString(coords), STEP_DEGREES).coords
        ]
        if public:
            if tags.get("highway") != "track":
                # Only where a path or track meets it matters, and a city has very
                # many roads: they are added last, by their own corners
                known = (self.walk, self.ride, self.tracks)
                self.cars.update(
                    p for p in map(tuple, coords) if any(p in k for k in known)
                )
                return
            for a, b in zip(line, line[1:]):
                self.tracks[a].add(b)
                self.tracks[b].add(a)
        factor = _factor(tags)
        name = tags.get("name", "")
        for a, b in zip(line, line[1:]):
            far = metres(a, b)
            if walked:
                technical = tags.get("sac_scale") in TECHNICAL
                edge = Edge(far, far * factor, name, road, technical)
                for here, there in ((a, b), (b, a)):
                    known = self.walk[here].get(there)
                    if known is None or edge.cost < known.cost:
                        self.walk[here][there] = edge
            # Tracks cars use are ridden past a gate, unless bikes are barred
            track = tags.get("highway") == "track" and is_open_to_cars(tags)
            if is_ridden(tags) or (
                track and tags.get("bicycle") not in osm_files.NO_ENTRY
            ):
                self.ride[a][b] = self.ride[b][a] = far
                if is_ridden(tags):
                    self.gated.add(frozenset((a, b)))

    def drive(self) -> None:
        """A car goes on from the roads along good tracks, and no other way."""
        queue = list(self.cars)
        while queue:
            for other in self.tracks.get(queue.pop(), ()):
                if other not in self.cars:
                    self.cars.add(other)
                    queue.append(other)

    def park(self, parkings: Iterable[Spot]) -> None:
        """
        Parking by a path is where it is set out on, unless it is by a closed road,
        where no car gets.
        """
        parkings, paths = list(parkings), list(self.walk)
        closed = [s for s in self.rides if s not in self.cars]
        if not paths or not parkings:
            return
        latitude = paths[0][1]
        scale = np.array([math.cos(math.radians(latitude)), 1.0]) * METERS_PER_DEGREE
        flat = shapely.points(np.array(parkings) * scale)
        if closed:
            tree = shapely.STRtree(shapely.points(np.array(closed) * scale))
            behind = set(tree.query(flat, "dwithin", distance=PARKED_M)[0].tolist())
            flat = np.array(
                [at for i, at in enumerate(flat) if i not in behind], dtype=object
            )
        tree = shapely.STRtree(shapely.points(np.array(paths) * scale))
        near = tree.query(flat, "dwithin", distance=PARKED_M)[1]
        self.cars.update(paths[i] for i in near)

    def find_rides(self, limit_m: float = 20_000.0) -> None:
        """
        How far a ride from a car to each spot past a gate is. An open track, however
        rough, is no reason to ride.
        """
        cost = {spot: 0.0 for spot in self.ride if spot in self.cars}
        queue = [(0.0, spot, False) for spot in cost]
        heapq.heapify(queue)
        self.rides = {}
        while queue:
            so_far, here, past = heapq.heappop(queue)
            if so_far > cost[here]:
                continue
            if past:
                self.rides[here] = so_far
            for other, step in self.ride.get(here, {}).items():
                further = so_far + step
                if further <= limit_m and further < cost.get(other, math.inf):
                    cost[other] = further
                    gated = past or frozenset((here, other)) in self.gated
                    heapq.heappush(queue, (further, other, gated))

    def find_on_foot(self) -> None:
        cost = {spot: 0.0 for spot in self.walk if spot in self.cars}
        queue = [(0.0, spot) for spot in cost]
        heapq.heapify(queue)
        while queue:
            so_far, here = heapq.heappop(queue)
            if so_far > cost[here]:
                continue
            for other, edge in self.walk[here].items():
                further = so_far + edge.metres
                near = further <= ON_FOOT_M and not edge.on_road
                if near and further < cost.get(other, math.inf):
                    cost[other] = further
                    heapq.heappush(queue, (further, other))
        self.on_foot = cost


def network(
    ways: Iterable[tuple[dict, Sequence[Spot]]], parkings: Iterable[Spot]
) -> Network:
    """`ways` are their tags and points."""
    found = Network()
    roads = []
    for tags, coords in ways:
        if tags.get("highway") != "track" and _is_public_road(tags):
            roads.append((tags, coords))
        else:
            found.add(tags, coords)
    for tags, coords in roads:
        found.add(tags, coords)
    found.drive()
    found.find_rides(math.inf)  # So that parking past a gate is known
    found.park(parkings)
    found.drive()  # And on from the parking
    found.find_rides()
    found.find_on_foot()
    return found


def _is_same_ground(a: Route, b: Route) -> bool:
    def steps(route: Route) -> dict[frozenset, float]:
        return {
            frozenset(pair): metres(*pair)
            for pair in zip(route.points, route.points[1:])
        }

    one, other = steps(a), steps(b)
    shared = sum(one[key] for key in one.keys() & other.keys())
    # Of the longer, as another way up often joins the first for its last miles
    return shared >= SHARED_SHARE * max(sum(one.values()), sum(other.values()))


def _search(
    found: Network, summit: Spot, used: dict[frozenset, int]
) -> list[tuple[Route, float]]:
    """
    The shortest way to each place to set out, not counting ground behind another, with
    how much work it is. Ground in `used` is steered off.
    """
    cost, came = {summit: 0.0}, {}
    walked = {summit: 0.0}  # In metres, whatever the way is like
    queue = [(0.0, summit)]
    ends: list[tuple[Spot, float]] = []  # Where, how far the ride there is
    while queue:
        so_far, here = heapq.heappop(queue)
        if so_far > cost[here]:
            continue
        before: Optional[Edge] = None
        if here in came:
            before = found.walk[here][came[here]]
        if here in found.cars and here != summit:
            ends.append((here, 0.0))
            continue
        # A ride ends where the way leaves the closed road for a path
        ride = found.rides.get(here)
        off_road = before is not None and not before.on_road
        far = ride is not None and ride >= RIDE_MIN_M
        # Not where a footpath from a car makes a walk short enough of it
        afoot = walked[here] + found.on_foot.get(here, math.inf) <= MAX_WALK_M
        if off_road and far and not afoot:
            ends.append((here, ride))
            continue
        for other, edge in found.walk.get(here, {}).items():
            step = edge.cost * PENALTY ** used.get(frozenset((here, other)), 0)
            further = so_far + step
            so_long = walked[here] + edge.metres
            if so_long <= MAX_WALK_M and further < cost.get(other, math.inf):
                cost[other], came[other], walked[other] = further, here, so_long
                heapq.heappush(queue, (further, other))

    routes = []
    for start, ride in ends:
        points, names = [start], defaultdict(float)
        roads = defaultdict(float)
        walk = technical = work = 0.0
        while points[-1] != summit:
            here, after = points[-1], came[points[-1]]
            edge = found.walk[here][after]
            walk += edge.metres
            work += edge.cost
            technical += edge.metres * edge.technical
            if edge.name:
                (roads if edge.on_road else names)[edge.name] += edge.metres
            points.append(after)
        if walk:
            # A way is named for its trails, and for a road only if it has none
            route = Route(points, walk, ride, dict(names or roads), technical)
            routes.append((route, work + ride * RIDE_WORTH))
    return routes


def routes_to(found: Network, place: Spot) -> list[Route]:
    """The ways to a place, the least work first."""
    near = [
        (metres(spot, place), spot)
        for spot in found.walk
        if abs(spot[1] - place[1]) < 0.002 and metres(spot, place) <= TO_PLACE_M
    ]
    if not near:
        return []
    summit = min(near)[1]
    seen: dict[tuple, tuple[float, Route]] = {}
    used: dict[frozenset, int] = defaultdict(int)
    for _ in range(SEARCHES):
        routes = sorted(_search(found, summit, used), key=lambda r: r[1])
        for route, work in routes[:MAX_ROUTES]:
            seen.setdefault(tuple(route.points), (work, route))
            for pair in zip(route.points, route.points[1:]):
                used[frozenset(pair)] = min(used[frozenset(pair)] + 1, 4)
    # Where a car gets near, that is how people go
    ranked = [route for _, route in sorted(seen.values(), key=lambda r: r[0])]
    if any(not route.ride_m for route in ranked):
        ranked = [route for route in ranked if not route.ride_m]

    kept: list[Route] = []
    # A climber's way doesn't say how long a walker's may be
    walkable = [r for r in ranked if not r.is_technical]
    longest = LONGEST * (walkable or ranked)[0].effort if ranked else 0.0
    for route in ranked:
        if len(kept) == MAX_ROUTES:
            break
        if route.effort <= longest and not any(
            _is_same_ground(route, other) for other in kept
        ):
            kept.append(route)
    return kept
