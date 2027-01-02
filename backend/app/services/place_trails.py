"""
Trails to peaks, viewpoints and waterfalls that only paths without a name lead to, such
as West Baldy. Imports otherwise put trails together from paths with a name.

Each is named after its place, and goes there from the nearest road or parking. A place
that is only reached by way of another trail gets none: see services.place_hikes.
"""

import heapq
import math
import re
from collections import defaultdict
from collections.abc import Collection, Iterable, Mapping
from typing import Any, Optional

import numpy as np
import shapely
from shapely.geometry import LineString, Point, box
from shapely.geometry.base import BaseGeometry

from app.services.osm_lines import MIN_TRAIL_M
from app.services.trail_line import METERS_PER_DEGREE, geodesic_length
from app.services.trail_names import have_same_name
from app.services.trail_rules import is_inactive_way

Element = dict[str, Any]
Spot = tuple[float, float]

# A longer way along paths that nobody named is a guess at a hike
MAX_WAY_M = 8_000.0
# A path this close to the place gets there
AT_PLACE_M = 30.0
# Trails this near a place already lead there, and are found by it
REACHED_M = 150.0
# A trail of the same name this near is the one to the place, though it stops short
SAME_NAME_M = 1_000.0
# Node ids are far below this, so these never meet the ids of ways and routes
FIRST_ID = 10**12
# More of these than of paths is a garden or a town
TOWN_KINDS = ("footway", "pedestrian", "steps", "service", "residential")
MOST_OF_WAY = 0.5
DRIVING_TAGS = ("access", "vehicle", "motor_vehicle", "motorcar")


def is_for_hikers(tags: Mapping[str, str]) -> bool:
    """
    Whether a path without a name is more than a road through the woods, or than what
    people trod where there is no trail, which parks may not want them to.
    """
    if is_inactive_way(tags) or tags.get("informal") == "yes":
        return False
    if tags.get("footway") in ("sidewalk", "crossing"):
        return False
    return (
        tags.get("highway") not in ("track", "service", "unclassified", "residential")
        or "sac_scale" in tags
        or tags.get("foot") == "designated"
        or any(tags.get(key) in ("no", "private") for key in DRIVING_TAGS)
    )


def _degrees(metres: float, latitude: float) -> float:
    return metres / METERS_PER_DEGREE / math.cos(math.radians(latitude))


def _metres(a: Spot, b: Spot) -> float:
    """Close enough for the steps of a path, and far faster than over the ellipsoid."""
    east = (b[0] - a[0]) * math.cos(math.radians((a[1] + b[1]) / 2))
    return math.hypot(east, b[1] - a[1]) * METERS_PER_DEGREE


def reach_of(places: list[Element]) -> shapely.STRtree:
    """Boxes that hold every way to these places that isn't too long."""
    reach = [_degrees(MAX_WAY_M, place["lat"]) for place in places]
    return shapely.STRtree(
        [
            box(p["lon"] - r, p["lat"] - r, p["lon"] + r, p["lat"] + r)
            for p, r in zip(places, reach)
        ]
    )


def _near_any(ways: Iterable[Element], places: list[Element]) -> list[Element]:
    """The ways that a way to one of the places could go along. Most of a city can't."""
    around = reach_of(places)
    return [
        way
        for way in ways
        if len(spots := _spots(way)) > 1
        and len(around.query(LineString(spots), "intersects"))
    ]


def _spots(way: Element) -> list[Spot]:
    return [(p["lon"], p["lat"]) for p in way.get("geometry") or [] if p]


def metres_from(shape: BaseGeometry, at: Spot) -> float:
    scale = (METERS_PER_DEGREE * math.cos(math.radians(at[1])), METERS_PER_DEGREE)
    flat = shapely.transform(shape, lambda points: (points - at) * scale)
    return float(flat.distance(Point(0, 0)))


def near_m(tree: shapely.STRtree, at: Spot, metres: float) -> list[int]:
    """
    What in the tree is within some metres. A degree east is shorter than one north, so
    the tree alone finds too much.
    """
    found = tree.query(Point(at), "dwithin", _degrees(metres, at[1]))
    return [int(i) for i in found if metres_from(tree.geometries[i], at) <= metres]


class _Paths:
    def __init__(self, ways: Iterable[Element]):
        self.steps: dict[Spot, dict[Spot, tuple[float, int]]] = defaultdict(dict)
        self.ways: dict[int, Element] = {}
        for way in ways:
            self.ways[way["id"]] = way
            spots = _spots(way)
            for a, b in zip(spots, spots[1:]):
                if a != b:
                    step = (_metres(a, b), way["id"])
                    self.steps[a].setdefault(b, step)
                    self.steps[b].setdefault(a, step)
        self._spots = list(self.steps)
        self._tree = shapely.STRtree(shapely.points(self._spots or np.empty((0, 2))))

    def near(self, at: Spot) -> list[Spot]:
        """
        Those that get to the place, the nearest first. The nearest of all can be on a
        path that leads nowhere.
        """
        reach = _degrees(AT_PLACE_M, at[1])
        found = self._tree.query(Point(at), "dwithin", reach)
        away = [(geodesic_length([at, self._spots[i]]), self._spots[i]) for i in found]
        return [spot for distance, spot in sorted(away) if distance <= AT_PLACE_M]

    def way_from(self, ends: Collection[Spot], place: Spot) -> Optional[list[Spot]]:
        """The shortest one to the place from any of the ends, if it isn't too long."""
        cost, next_to, queue = {place: 0.0}, {}, [(0.0, place)]
        while queue:
            so_far, spot = heapq.heappop(queue)
            if so_far > cost[spot]:
                continue
            if spot in ends:
                way = [spot]
                while way[-1] != place:
                    way.append(next_to[way[-1]])
                return way
            for other, (step, _) in self.steps[spot].items():
                further = so_far + step
                if further <= MAX_WAY_M and further < cost.get(other, math.inf):
                    cost[other], next_to[other] = further, spot
                    heapq.heappush(queue, (further, other))
        return None

    def members(self, way: list[Spot]) -> list[Element]:
        """The parts of the map's ways that it goes along, as a route has them."""
        parts: list[tuple[int, list[Spot]]] = []
        for a, b in zip(way, way[1:]):
            _, id = self.steps[a][b]
            if not parts or parts[-1][0] != id:
                parts.append((id, [a]))
            parts[-1][1].append(b)
        return [
            {
                "type": "way",
                "ref": id,
                "role": "",
                "tags": self.ways[id].get("tags", {}),
                "geometry": [{"lon": lon, "lat": lat} for lon, lat in spots],
            }
            for id, spots in parts
        ]


def _is_in_town(members: list[Element]) -> bool:
    lengths: dict[bool, float] = defaultdict(float)
    for way in members:
        tags = way["tags"]
        is_street = tags.get("highway") in TOWN_KINDS and "sac_scale" not in tags
        lengths[is_street] += geodesic_length(_spots(way))
    return lengths[True] > MOST_OF_WAY * sum(lengths.values())


def is_goal(tags: Mapping[str, str]) -> bool:
    """A peak, viewpoint or waterfall whose name is more than its height."""
    return bool(re.search(r"[^\W\d_]{2}", tags.get("name", ""))) and (
        tags.get("natural") == "peak"
        or tags.get("tourism") == "viewpoint"
        or tags.get("waterway") == "waterfall"
    )


def place_id(trail: Element) -> int:
    """The id of the node that one of these leads to."""
    return -trail["id"] - FIRST_ID


def place_trails(
    places: Iterable[Element],
    ways: Iterable[Element],
    trails: Iterable[tuple[str, LineString]],
    starts: Collection[Spot],
    drop_on_the_way: bool = True,
) -> list[Element]:
    """
    As the import gets hiking routes. `places` are nodes, `ways` the paths without a
    name, `trails` the names and lines of those there are,
    and `starts` the spots where the ways meet a road or parking. Places on the way to a
    further one are left out, unless the caller does that over more than these.
    """
    names, lines = [], []
    for name, line in trails:
        names.append(name)
        lines.append(line)
    tree = shapely.STRtree(lines)
    ends = set(starts)

    lacking = []
    for place in places:
        at = (place["lon"], place["lat"])
        if not is_goal(place["tags"]) or near_m(tree, at, REACHED_M):
            continue
        name = place["tags"]["name"].strip()
        if not any(
            have_same_name(names[i], name) for i in near_m(tree, at, SAME_NAME_M)
        ):
            lacking.append(place)
    if not lacking:
        return []
    hikeable = (way for way in ways if is_for_hikers(way.get("tags", {})))
    paths = _Paths(_near_any(hikeable, lacking))

    found = []
    for place in lacking:
        at, name = (place["lon"], place["lat"]), place["tags"]["name"].strip()
        for spot in paths.near(at):
            way = paths.way_from(ends, spot)
            if not way or len(way) < 2 or geodesic_length(way) < MIN_TRAIL_M:
                continue
            members = paths.members(way)
            if not _is_in_town(members):
                length = geodesic_length(way)
                found.append((length, place["id"], name, at, way, members))
                break
    made = [
        {
            "type": "relation",
            "id": -(FIRST_ID + id),
            "tags": {"name": name},
            "members": members,
            "at": at,  # Where the place is, which the line only gets near
        }
        for _, id, name, at, _, members in found
    ]
    return not_on_the_way(made) if drop_on_the_way else made


def line_of(trail: Element) -> list[Spot]:
    return [spot for member in trail["members"] for spot in _spots(member)]


def not_on_the_way(trails: list[Element]) -> list[Element]:
    """Without those to a place that a longer one passes."""
    made, passed = [], []
    # The longest first, since others can be on the way there
    for trail in sorted(trails, key=lambda t: (-geodesic_length(line_of(t)), -t["id"])):
        at = trail["at"]
        if any(metres_from(line, at) <= REACHED_M for line in passed):
            continue
        passed.append(LineString(line_of(trail)))
        made.append(trail)
    return made
