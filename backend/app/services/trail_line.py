"""Positions along a trail, in real metres."""

from functools import cached_property
from typing import Optional

import numpy as np
import pyproj
from geoalchemy2.shape import to_shape
from shapely import wkt
from shapely.geometry import LineString

GEOD = pyproj.Geod(ellps="WGS84")
METERS_PER_DEGREE = 111_320.0
# Longer segments are split, so that treating each one as straight stays accurate.
MAX_SEGMENT_M = 1000.0
# Stops a line of huge jumps, saved before uploads were checked, from filling memory
MAX_ADDED_POINTS = 100_000
# How far a simplified line may stray, unless that leaves too many points
SIMPLIFY_M = 5.0
# A trail whose ends are this close comes back to where it starts
LOOP_ENDS_M = 200.0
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


class TrailLine:
    """A line that can be measured, cut and searched by distance from its start."""

    def __init__(self, coords, breaks=None):
        """
        `breaks` are vertices that weren't reached on foot, as after a gap in a
        recording. The way there has no length.
        """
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
            pieces = [
                np.linspace(a, b, n, endpoint=False)
                for a, b, n in zip(points[:-1], points[1:], parts)
            ]
            points = np.vstack([*pieces, points[-1:]])
            steps = np.repeat(steps / parts, parts)
        self.points = points
        self.steps = steps
        self.at = np.concatenate([[0.0], np.cumsum(steps)])

    @classmethod
    def of(cls, geometry, breaks=None) -> "TrailLine":
        """
        From a shapely line or a geometry column's value, which is still the text it
        was set to until the row is loaded from the database.
        """
        if isinstance(geometry, str):
            geometry = wkt.loads(geometry.split(";")[-1])  # After any "SRID=4326;"
        elif not isinstance(geometry, LineString):
            geometry = to_shape(geometry)
        return cls(geometry.coords, breaks)

    @property
    def length(self) -> float:
        return float(self.at[-1])

    @cached_property
    def is_loop(self) -> bool:
        return bool(np.array_equal(self.points[0], self.points[-1])) and self.length > 0

    @cached_property
    def is_one_way(self) -> bool:
        """Whether it ends somewhere else than it starts, so its length is one way."""
        ends = [*self.points[0], *self.points[-1]]
        return GEOD.inv(*ends)[2] > min(LOOP_ENDS_M, self.length / 4)

    @property
    def shape(self) -> str:
        """
        "loop" if it ends where it starts, "lollipop" for a path to a loop, and
        otherwise "out_and_back", as it is hiked there and back.
        """
        if not self.is_one_way:
            return "loop"
        return "lollipop" if self.end_loop else "out_and_back"

    @cached_property
    def end_loop(self) -> Optional[tuple[float, float]]:
        """
        Where the loop at one of its ends starts and stops, on a line that is a path to
        a loop: that end is a place the line passes elsewhere too. None without one.
        """
        loops = []
        for end in (self.points[0], self.points[-1]):
            passes = self.at[(self.points == end).all(axis=1)]
            loops.append((float(passes[0]), float(passes[-1])))
        start, stop = max(loops, key=lambda loop: loop[1] - loop[0])
        return (start, stop) if self.is_one_way and stop > start else None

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
