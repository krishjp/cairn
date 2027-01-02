"""
Trails to peaks, viewpoints and waterfalls that only paths without a name lead to, such
as West Baldy. Imports otherwise put trails together from paths with a name.

Each is named after its place, and goes there from the nearest trail or road. Where
people set out is then told as for other trails: see services.approaches.
"""

import heapq
import math
import re
from collections import defaultdict
from collections.abc import Collection, Iterable, Mapping
from typing import Any, Optional

import shapely
from shapely.geometry import LineString, Point

from app.services.last_stretch import AT_PLACE_M, Place
from app.services.osm_lines import MIN_TRAIL_M
from app.services.trail_line import METERS_PER_DEGREE, geodesic_length
from app.services.trail_names import have_same_name
from app.services.trail_rules import is_inactive_way

Element = dict[str, Any]
Spot = tuple[float, float]

# A longer way along paths that nobody named is a guess at a hike
MAX_WAY_M = 8_000.0
# Trails this near a place already lead there, and are found by it
REACHED_M = 150.0
# A trail of the same name this near is the one to the place, though it stops short
SAME_NAME_M = 1_000.0
# Node ids are far below this, so these never meet the ids of ways and routes
FIRST_ID = 10**12
DRIVING_TAGS = ("access", "vehicle", "motor_vehicle", "motorcar")


def is_for_hikers(tags: Mapping[str, str]) -> bool:
    """Whether a path without a name is more than a road through the woods."""
    if is_inactive_way(tags):
        return False
    return (
        tags.get("highway") not in ("track", "service", "unclassified", "residential")
        or "sac_scale" in tags
        or tags.get("foot") == "designated"
        or any(tags.get(key) in ("no", "private") for key in DRIVING_TAGS)
    )


def _degrees(metres: float, latitude: float) -> float:
    return metres / METERS_PER_DEGREE / math.cos(math.radians(latitude))


def _spots(way: Element) -> list[Spot]:
    return [(p["lon"], p["lat"]) for p in way.get("geometry") or [] if p]


class _Paths:
    def __init__(self, ways: Iterable[Element]):
        self.steps: dict[Spot, dict[Spot, tuple[float, int]]] = defaultdict(dict)
        self.ways: dict[int, Element] = {}
        for way in ways:
            self.ways[way["id"]] = way
            spots = _spots(way)
            for a, b in zip(spots, spots[1:]):
                if a != b:
                    step = (geodesic_length([a, b]), way["id"])
                    self.steps[a].setdefault(b, step)
                    self.steps[b].setdefault(a, step)
        self._spots = list(self.steps)
        self._tree = shapely.STRtree([Point(spot) for spot in self._spots])

    def nearest(self, at: Spot) -> Optional[Spot]:
        reach = _degrees(AT_PLACE_M, at[1])
        found = self._tree.query(Point(at), "dwithin", reach)
        away = [(geodesic_length([at, self._spots[i]]), self._spots[i]) for i in found]
        distance, spot = min(away, default=(math.inf, None))
        return spot if distance <= AT_PLACE_M else None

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


def place_trails(
    places: Iterable[tuple[int, Place]],
    ways: Iterable[Element],
    trails: Iterable[tuple[str, LineString]],
    starts: Collection[Spot],
) -> list[Element]:
    """
    As the import gets hiking routes. `places` come with their node's id, `ways` are the
    paths that aren't part of a trail, `trails` the names and lines of those there are,
    and `starts` the spots where the ways meet a road.
    """
    paths = _Paths(way for way in ways if is_for_hikers(way.get("tags", {})))
    names, lines = [], []
    for name, line in trails:
        names.append(name)
        lines.append(line)
    tree = shapely.STRtree(lines)
    ends = {point[:2] for line in lines for point in line.coords} | set(starts)

    def near(at: Spot, metres: float) -> Collection[int]:
        return tree.query(Point(at), "dwithin", _degrees(metres, at[1]))

    found = []
    for id, place in places:
        if not re.search(r"[^\W\d_]{2}", place.name):
            continue  # Only its height, which says nothing as the name of a trail
        if len(near(place.at, REACHED_M)):
            continue
        if any(have_same_name(names[i], place.name) for i in near(place.at, SAME_NAME_M)):
            continue
        spot = paths.nearest(place.at)
        way = spot and paths.way_from(ends, spot)
        if way and len(way) > 1 and geodesic_length(way) >= MIN_TRAIL_M:
            found.append((geodesic_length(way), id, place, way))
    # The longest first, since others can be on the way there
    found.sort(key=lambda trail: (-trail[0], trail[1]))
    made, passed = [], []
    for _, id, place, way in found:
        reach = _degrees(REACHED_M, place.at[1])
        if any(line.dwithin(Point(place.at), reach) for line in passed):
            continue
        passed.append(LineString(way))
        made.append(
            {
                "type": "relation",
                "id": -(FIRST_ID + id),
                "tags": {"name": place.name},
                "members": paths.members(way),
            }
        )
    return made
