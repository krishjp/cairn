"""
How hard the map says the paths of a trail are, by the scale of the Swiss Alpine Club
(the tag `sac_scale`). Stored on trails for difficulty ratings to use later.
"""

from collections.abc import Iterable
from pathlib import Path
from typing import Any, Optional

import numpy as np
import osmium
import shapely
from geoalchemy2.shape import to_shape
from shapely.geometry.base import BaseGeometry
from sqlmodel import Session, select, update

from app.models.models import CanonicalRoute, OfficialTrail, TrailApproach
from app.services.osm_lines import main_ways
from app.services.trail_line import GEOD, geodesic_length

# From a walk on a good path, to ground that needs hands, and then climbing skill. The
# fourth, alpine_hiking, is steep and exposed, and not always a path.
GRADES = (
    "hiking",
    "mountain_hiking",
    "demanding_mountain_hiking",
    "alpine_hiking",
    "demanding_alpine_hiking",
    "difficult_alpine_hiking",
)
# Trails whose lines are read at a time
BATCH = 2000
# OpenStreetMap has places to 7 decimals
SCALE = 10_000_000

# How much longer the way over a place can be that is on a step
ON_STEP_M = 0.01

Way = tuple[list, str]


def _points(coords) -> np.ndarray:
    places = np.round(np.asarray(coords, dtype=float)[:, :2] * SCALE).astype(np.int64)
    points = ((places[:, 0] + 180 * SCALE) << 31) + places[:, 1] + 90 * SCALE
    return points.astype(np.uint64)


def _place(point: np.uint64) -> tuple[float, float]:
    lon, lat = divmod(int(point), 1 << 31)
    return lon / SCALE - 180, lat / SCALE - 90


def _steps(points: np.ndarray) -> np.ndarray:
    """A number for each step between two points, the same in both directions."""
    low = np.minimum(points[:-1], points[1:])
    high = np.maximum(points[:-1], points[1:])
    return low * np.uint64(0x9E3779B97F4A7C15) ^ high  # Wraps round, as a hash


class Graded:
    """The steps of the paths that have a grade, to find those of a trail among."""

    def __init__(self, ways: Iterable[Way]):
        none = np.empty(0, np.uint64)
        steps, starts, ends, grades = [none], [none], [none], [np.empty(0, np.int8)]
        for coords, grade in ways:
            if grade in GRADES and len(coords) > 1:
                points = _points(coords)
                starts.append(points[:-1])
                ends.append(points[1:])
                steps.append(_steps(points))
                grades.append(np.full(len(points) - 1, GRADES.index(grade), np.int8))
        # Each step from both of its points, for lines that stop halfway
        both = np.concatenate([*starts, *ends])
        order = np.argsort(both, kind="stable")
        self.points = both[order]
        self.next = np.concatenate([*ends, *starts])[order]
        self.next_grades = np.concatenate([*grades, *grades])[order]
        self.steps, first = np.unique(np.concatenate(steps), return_index=True)
        self.grades = np.concatenate(grades)[first]

    def along(self, coords) -> dict[str, float]:
        """Metres of a line on each grade, easiest first. Without those that have none."""
        if not len(self.steps):
            return {}
        points = _points(coords)
        steps = _steps(points)
        at = np.minimum(np.searchsorted(self.steps, steps), len(self.steps) - 1)
        grades = np.where(self.steps[at] == steps, self.grades[at], -1)
        # A line that an admin ended between two points has only a part of that step
        if grades[0] < 0:
            grades[0] = self._part_from(points[1], coords[0])
        if grades[-1] < 0:
            grades[-1] = self._part_from(points[-2], coords[-1])
        is_known = grades >= 0
        lons, lats = np.asarray(coords, dtype=float)[:, :2].T
        metres = GEOD.line_lengths(lons, lats)[: len(steps)]
        on = np.bincount(grades[is_known], metres[is_known], minlength=len(GRADES))
        return {grade: round(float(m), 1) for grade, m in zip(GRADES, on) if m > 0}

    def _part_from(self, point: np.uint64, end) -> int:
        """The grade of the step that goes from a point over this end, or else -1."""
        first, last = (
            np.searchsorted(self.points, point, s) for s in ("left", "right")
        )
        a, c = _place(point), (float(end[0]), float(end[1]))
        for i in range(first, last):
            b = _place(self.next[i])
            there, rest = geodesic_length([a, c]), geodesic_length([c, b])
            if there + rest - geodesic_length([a, b]) < ON_STEP_M:
                return int(self.next_grades[i])
        return -1


def grades_of(element: dict[str, Any], coords) -> dict[str, float]:
    """The same for a trail as imports get it, along the line it was given."""
    members = element.get("members", [])
    if element["type"] == "way":
        members = [{**element, "role": ""}]
    ways = []
    for member in members:
        grade = member.get("tags", {}).get("sac_scale")
        ways += [(line, grade) for line in main_ways({"members": [member]})]
    return Graded(ways).along(coords)


def read_ways(path: Path) -> Iterable[Way]:
    """
    The paths of a map file that have a grade. Reads it twice, to keep the places of
    their points only: those of a whole region take a gigabyte.
    """
    graded = osmium.filter.KeyFilter("sac_scale")
    ways = [
        (np.array([node.ref for node in way.nodes], dtype=np.int64), grade)
        for way in osmium.FileProcessor(str(path), osmium.osm.WAY).with_filter(graded)
        if (grade := way.tags["sac_scale"]) in GRADES
    ]
    if not ways:
        return
    ids = np.unique(np.concatenate([refs for refs, _ in ways]))
    places = np.full((len(ids), 2), np.nan)
    nodes = osmium.FileProcessor(str(path), osmium.osm.NODE)
    for node in nodes.with_filter(osmium.filter.IdFilter(ids.tolist())):
        places[np.searchsorted(ids, node.id)] = node.location.lon, node.location.lat
    for refs, grade in ways:
        coords = places[np.searchsorted(ids, refs)]
        yield coords[~np.isnan(coords[:, 0])], grade


def _hardest(grades: dict[str, float]) -> Optional[str]:
    return max(grades, key=GRADES.index, default=None)


def _as_mapped(
    route: CanonicalRoute, approach: Optional[TrailApproach], coords: list
) -> list:
    """
    The part of a trail's line that imports grade: without the way there and the way
    back that were added, as near as the line tells. A full hike has no entry on the map, so all of it counts.
    """
    if route.osm_id is None:
        return coords
    added = [tuple(point[:2]) for point in route.way_back or []][1:-1]
    if added and [point[:2] for point in coords[-len(added) - 1 : -1]] == added:
        coords = coords[: -len(added) - 1]
    if approach and approach.status == "joined":
        way = {tuple(point[:2]) for point in approach.ways[0]["line"]}
        on_trail = (i for i, point in enumerate(coords) if point[:2] not in way)
        coords = coords[max(next(on_trail, 1) - 1, 0) :]
    return coords


def add_grades(
    session: Session, graded: Graded, area: BaseGeometry, dry_run: bool = False
) -> dict:
    """
    Sets it for every full trail in the area that the maps have. Returns how many trails
    have each grade.
    """
    shapely.prepare(area)
    # An agency's line isn't on the paths of the map, so imports have to tell for those
    official = select(OfficialTrail.route_id).where(
        OfficialTrail.status == "used", OfficialTrail.route_id.is_not(None)
    )
    ids = session.exec(
        select(CanonicalRoute.id).where(
            CanonicalRoute.parent_id.is_(None), CanonicalRoute.id.not_in(official)
        )
    ).all()
    counts: dict[Optional[str], int] = dict.fromkeys((*GRADES, None), 0)
    for start in range(0, len(ids), BATCH):
        rows = session.exec(
            select(CanonicalRoute, TrailApproach)
            .outerjoin(TrailApproach, TrailApproach.route_id == CanonicalRoute.id)
            .where(CanonicalRoute.id.in_(ids[start : start + BATCH]))
            .order_by(CanonicalRoute.id)
        ).all()
        for route, approach in rows:
            id, old = route.id, route.sac_scale
            line = to_shape(route.geometry)
            if not area.covers(line):
                continue
            # Imports know which part of such a line is the trail on the map
            has_more = route.way_back or (approach and approach.status == "joined")
            if route.osm_id is not None and has_more and old is not None:
                counts[_hardest(old)] += 1
                continue
            found = graded.along(_as_mapped(route, approach, list(line.coords)))
            counts[_hardest(found)] += 1
            if found != old and not dry_run:
                session.exec(
                    update(CanonicalRoute)
                    .where(CanonicalRoute.id == id)
                    .values(sac_scale=found)
                )
        if not dry_run:
            session.commit()
    return counts
