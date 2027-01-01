"""Positions along a trail, in real metres."""

from functools import cached_property
from typing import Optional

import numpy as np
import pyproj
from geoalchemy2.shape import to_shape
from shapely import wkt
from shapely.geometry import LineString, Polygon

from app.services.trail_names import is_loop_name, without_via

GEOD = pyproj.Geod(ellps="WGS84")
METERS_PER_DEGREE = 111_320.0
# Longer segments are split, so that treating each one as straight stays accurate.
MAX_SEGMENT_M = 1000.0
# Stops a line of huge jumps, saved before uploads were checked, from filling memory
MAX_ADDED_POINTS = 100_000
# How far a simplified line may stray, unless that leaves too many points
SIMPLIFY_M = 5.0
# A trail comes back to where it starts if its ends are this close, as a share of its
# length. Loops often miss a stretch on a road or another trail. Of trails with a wider
# gap, hardly more are loops than of any other, unless they are called one. Most of them
# are climbs with switchbacks, that end above their start.
LOOP_GAP_SHARE = 0.1
# Past CLOSED_GAP_M, a fifth of those with a wider gap than this end well above their
# start
LONG_LOOP_GAP_SHARE = 0.06
NAMED_LOOP_GAP_SHARE = 0.25
# A walk this long between the ends is another hike
MAX_LOOP_GAP_M = 1600.0
# A loop with less missing than either of these isn't worth closing
CLOSED_GAP_M = 200.0
CLOSED_GAP_SHARE = 0.25
# Two walks are as long if one isn't longer than this many times the other
ABOUT_AS_FAR = 1.1
# A loop along the way counts if it is this much of the trail, and this long
MIN_LOOP_SHARE = 0.1
MIN_LOOP_M = 200.0
# An end this close to another part of the line meets it there
MEETS_M = 15.0
# The area in a loop over its length squared, at most 0.08. A way there and back beside
# itself has hardly any.
MIN_ROUNDNESS = 0.01
# Two maps of one path are usually this close
SAME_PATH_M = 40.0


def geodesic_length(coords) -> float:
    """Length in metres of a line of (lon, lat) points."""
    if len(coords) < 2:
        return 0.0
    lons, lats = np.asarray(coords, dtype=float)[:, :2].T
    return float(GEOD.line_length(lons, lats))


def metres_per_degree(latitude: float) -> np.ndarray:
    return METERS_PER_DEGREE * np.array([np.cos(np.radians(latitude)), 1.0])


def in_metres(line: LineString, latitude: float) -> LineString:
    """The line on a flat map in metres, near this latitude."""
    return LineString(np.asarray(line.coords)[:, :2] * metres_per_degree(latitude))


def facing(line: LineString, other: LineString) -> LineString:
    """The line in the direction of another one of the same trail. Loops stay as is."""
    if line.is_closed or other.is_closed:
        return line
    (start, end), (first, last) = (
        (each.coords[0][:2], each.coords[-1][:2]) for each in (line, other)
    )
    same = geodesic_length([start, first]) + geodesic_length([end, last])
    turned = geodesic_length([start, last]) + geodesic_length([end, first])
    return line if same <= turned else line.reverse()


def line_of(geometry) -> LineString:
    """
    From a shapely line or a geometry column's value, which is still the text it was set
    to until the row is loaded from the database.
    """
    if isinstance(geometry, str):
        return wkt.loads(geometry.split(";")[-1])  # After any "SRID=4326;"
    return geometry if isinstance(geometry, LineString) else to_shape(geometry)


class TrailLine:
    """A line that can be measured, cut and searched by distance from its start."""

    def __init__(self, coords, breaks=None, name: str = ""):
        """
        `breaks` are vertices that weren't reached on foot, as after a gap in a
        recording. The way there has no length. The `name` of a trail helps to tell
        whether it is a loop.
        """
        self.is_named_loop = is_loop_name(name)
        # "Cable Mountain Trail via East Rim Trail" ends right above its start
        self.is_way_to = without_via(name) != name
        points = np.asarray(coords, dtype=float)[:, :2]
        steps = GEOD.inv(points[:-1, 0], points[:-1, 1], points[1:, 0], points[1:, 1])[
            2
        ]
        if breaks:
            steps = np.array(steps)
            steps[np.asarray(breaks) - 1] = 0.0
        # The vertices given and where they are, before any are added below
        self.vertices = points
        self.gaps = list(breaks or [])
        self.has_drive = False
        self.vertices_at = np.concatenate([[0.0], np.cumsum(steps)])
        longest = max(MAX_SEGMENT_M, float(steps.sum()) / MAX_ADDED_POINTS)
        parts = np.maximum(np.ceil(steps / longest), 1).astype(int)
        if parts.max(initial=1) > 1:
            split = np.repeat(points[:-1], parts, axis=0)
            first = np.cumsum(parts) - parts
            # Few are this long, even on a trail with 100,000 points
            for i in np.flatnonzero(parts > 1):
                split[first[i] : first[i] + parts[i]] = np.linspace(
                    points[i], points[i + 1], parts[i], endpoint=False
                )
            points = np.vstack([split, points[-1:]])
            steps = np.repeat(steps / parts, parts)
        self.points = points
        self.steps = steps
        self.at = np.concatenate([[0.0], np.cumsum(steps)])

    @classmethod
    def of(cls, geometry, breaks=None, name: str = "") -> "TrailLine":
        """From a shapely line or a geometry column's value."""
        return cls(line_of(geometry).coords, breaks, name)

    @property
    def length(self) -> float:
        return float(self.at[-1])

    @cached_property
    def is_loop(self) -> bool:
        return bool(np.array_equal(self.points[0], self.points[-1])) and self.length > 0

    @cached_property
    def gap_m(self) -> float:
        """How far its end is from its start."""
        return float(GEOD.inv(*self.points[0], *self.points[-1])[2])

    @property
    def is_closed(self) -> bool:
        """Whether nothing worth adding is missing between its end and its start."""
        return self.gap_m <= min(CLOSED_GAP_M, CLOSED_GAP_SHARE * self.length)

    @cached_property
    def is_one_way(self) -> bool:
        """Whether it ends somewhere else than it starts, so its length is one way."""
        if self.is_named_loop:
            share = NAMED_LOOP_GAP_SHARE
        else:
            is_wide = self.gap_m > CLOSED_GAP_M
            share = LONG_LOOP_GAP_SHARE if is_wide else LOOP_GAP_SHARE
        widest = CLOSED_GAP_M if self.is_way_to else MAX_LOOP_GAP_M
        if self.gap_m > min(widest, share * self.length):
            return True
        if self.is_closed or not self._longest_loop:
            return False
        # The gap can be the path to the loop, which is on the map and walked twice
        start, stop = self._longest_loop
        there_and_back = 2 * self.length - (stop - start)
        return there_and_back <= ABOUT_AS_FAR * (self.length + self.gap_m)

    @property
    def is_open_loop(self) -> bool:
        """Whether it is called a loop, and the map has only a part of it."""
        return self.is_named_loop and self.shape == "out_and_back"

    @property
    def shape(self) -> str:
        """
        "loop" if it ends where it starts, "lollipop" for a path with a loop on it, and
        otherwise "out_and_back", as it is hiked there and back.
        """
        if not self.is_one_way:
            return "loop"
        return "lollipop" if self.inner_loop else "out_and_back"

    @cached_property
    def inner_loop(self) -> Optional[tuple[float, float]]:
        """
        Where the longest loop on a path starts and stops, which people going there and
        back walk once. It is at one of the ends, or along the way. None without one.
        """
        return self._longest_loop if self.is_one_way else None

    @property
    def starts_with_loop(self) -> bool:
        """Whether its first point is on a loop, even if a longer one comes later."""
        return self.is_one_way and self._loop_from(0) is not None

    @cached_property
    def _longest_loop(self) -> Optional[tuple[float, float]]:
        at_ends = [self._loop_from(0), self._loop_from(len(self.points) - 1)]
        loops = [loop for loop in (*at_ends, self._loop_between()) if loop]
        return max(loops, key=lambda loop: loop[1] - loop[0], default=None)

    def _loop_from(self, end: int) -> Optional[tuple[float, float]]:
        """The loop at the first or last point: where it is on the line again."""
        place, here = self.points[end], self.at[end]
        passes = self.at[(self.points == place).all(axis=1)]
        if passes[-1] > passes[0]:  # Not only a point that is listed twice
            return float(passes[0]), float(passes[-1])
        away, position = self._nearest_on_segments(*place)
        away[np.abs(position - here) < self._min_loop_m] = np.inf
        nearest = int(away.argmin())
        if away[nearest] > MEETS_M:
            return None
        start, stop = sorted((float(here), float(position[nearest])))
        flat = np.asarray(self.slice(start, stop).coords) * metres_per_degree(place[1])
        is_round = Polygon(flat).area >= MIN_ROUNDNESS * (stop - start) ** 2
        return (start, stop) if is_round else None

    def _loop_between(self) -> Optional[tuple[float, float]]:
        """The longest way from a point back to the same one."""
        _, point = np.unique(self.points, axis=0, return_inverse=True)
        point = point.ravel()
        first = np.full(point.max() + 1, np.inf)
        np.minimum.at(first, point, self.at)
        around = self.at - first[point]
        stop = int(around.argmax())
        if around[stop] < self._min_loop_m:
            return None
        return float(first[point[stop]]), float(self.at[stop])

    @property
    def _min_loop_m(self) -> float:
        return max(MIN_LOOP_M, MIN_LOOP_SHARE * self.length)

    def point_at(self, distance_m: float) -> tuple[float, float]:
        return (
            float(np.interp(distance_m, self.at, self.points[:, 0])),
            float(np.interp(distance_m, self.at, self.points[:, 1])),
        )

    def slice(self, start_m: float, end_m: float) -> LineString:
        inside = (self.at > start_m) & (self.at < end_m)
        return LineString(
            [
                self.point_at(start_m),
                *map(tuple, self.points[inside]),
                self.point_at(end_m),
            ]
        )

    def simplified(
        self, max_points: int, tolerance_m: float = SIMPLIFY_M
    ) -> list[tuple[float, float, float]]:
        """
        Fewer (lon, lat, distance from the start) points with nearly the same shape.
        Distances are the full line's, since the simplified one is shorter.
        """
        scale = np.array(
            [
                METERS_PER_DEGREE * np.cos(np.radians(self.points[:, 1].mean())),
                METERS_PER_DEGREE,
            ]
        )
        # The distance goes along as the height, which simplifying keeps but ignores
        line = LineString(np.column_stack([self.points * scale, self.at]))
        tolerance = tolerance_m
        simple = line.simplify(tolerance, preserve_topology=False)
        while len(simple.coords) > max_points:
            tolerance *= 1.25
            simple = line.simplify(tolerance, preserve_topology=False)
        return [
            (round(x / scale[0], 5), round(y / scale[1], 5), round(at, 1))
            for x, y, at in simple.coords
        ]

    def _nearest_on_segments(self, lon: float, lat: float):
        """For every segment: distance in metres to the point, and the position there."""
        scale = np.array(
            [METERS_PER_DEGREE * np.cos(np.radians(lat)), METERS_PER_DEGREE]
        )
        local = (self.points - [lon, lat]) * scale
        start, along = local[:-1], np.diff(local, axis=0)
        squared = np.maximum((along**2).sum(axis=1), 1e-12)
        fraction = np.clip(-(start * along).sum(axis=1) / squared, 0, 1)
        away = np.hypot(*(start + along * fraction[:, None]).T)
        return away, self.at[:-1] + fraction * self.steps

    def locate(self, lon: float, lat: float) -> tuple[float, float]:
        """The nearest place on the line: (position, distance from the line)."""
        away, position = self._nearest_on_segments(lon, lat)
        nearest = int(away.argmin())
        return float(position[nearest]), float(away[nearest])

    def locate_all(self, lon: float, lat: float, max_away_m: float) -> list[float]:
        """
        Every pass of the line by the point, for lines that loop or double back.
        Empty if the line never comes within `max_away_m`.
        """
        away, position = self._nearest_on_segments(lon, lat)
        limit = away.min() + 10
        if away.min() > max_away_m:
            return []
        near = np.flatnonzero(away <= limit)
        # Consecutive segments are one pass
        passes = np.split(near, np.flatnonzero(np.diff(near) > 1) + 1)
        return [float(position[p[away[p].argmin()]]) for p in passes]
