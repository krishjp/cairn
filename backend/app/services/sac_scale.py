"""
How hard the map says the paths of a trail are, by the scale of the Swiss Alpine Club
(the tag `sac_scale`). Stored on trails for difficulty ratings to use later.
"""

from collections.abc import Iterable
from pathlib import Path
from typing import Any, Optional

import numpy as np
import osmium
from sqlmodel import Session, select, update
from geoalchemy2.shape import to_shape

from app.models.models import CanonicalRoute
from app.services.osm_lines import main_ways
from app.services.trail_line import GEOD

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

Way = tuple[list, str]


def _steps(coords) -> np.ndarray:
    """A number for each step between two points, the same in both directions."""
    places = np.round(np.asarray(coords, dtype=float)[:, :2] * SCALE).astype(np.int64)
    points = ((places[:, 0] + 180 * SCALE) << 31) + places[:, 1] + 90 * SCALE
    points = points.astype(np.uint64)
    low = np.minimum(points[:-1], points[1:])
    high = np.maximum(points[:-1], points[1:])
    return low * np.uint64(0x9E3779B97F4A7C15) ^ high  # Wraps round, as a hash


class Graded:
    """The steps of the paths that have a grade, to find those of a trail among."""

    def __init__(self, ways: Iterable[Way]):
        steps, grades = [np.empty(0, np.uint64)], [np.empty(0, np.int8)]
        for coords, grade in ways:
            if grade in GRADES and len(coords) > 1:
                found = _steps(coords)
                steps.append(found)
                grades.append(np.full(len(found), GRADES.index(grade), np.int8))
        self.steps, first = np.unique(np.concatenate(steps), return_index=True)
        self.grades = np.concatenate(grades)[first]

    def along(self, coords) -> dict[str, float]:
        """Metres of a line on each grade, easiest first. Without those that have none."""
        if not len(self.steps):
            return {}
        steps = _steps(coords)
        at = np.minimum(np.searchsorted(self.steps, steps), len(self.steps) - 1)
        is_known = self.steps[at] == steps
        lons, lats = np.asarray(coords, dtype=float)[:, :2].T
        metres = GEOD.line_lengths(lons, lats)[: len(steps)]
        on = np.bincount(
            self.grades[at][is_known], metres[is_known], minlength=len(GRADES)
        )
        return {grade: round(float(m), 1) for grade, m in zip(GRADES, on) if m > 0}


def grades_of(element: dict[str, Any], coords) -> dict[str, float]:
    """The same for a trail as imports get it, along the line it was given."""
    whole = element.get("tags", {}).get("sac_scale") if element["id"] > 0 else None
    if element["type"] == "way":
        return Graded([(coords, whole)]).along(coords)
    ways = []
    for member in element.get("members", []):
        grade = member.get("tags", {}).get("sac_scale") or whole
        ways += [(line, grade) for line in main_ways({"members": [member]})]
    return Graded(ways).along(coords)


def read_ways(path: Path) -> Iterable[Way]:
    """The paths of a map file that have a grade."""
    graded = osmium.filter.KeyFilter("sac_scale").enable_for(osmium.osm.WAY)
    entities = osmium.osm.NODE | osmium.osm.WAY
    ways = osmium.FileProcessor(str(path), entities).with_locations()
    for way in ways.with_filter(osmium.filter.EntityFilter(osmium.osm.WAY)).with_filter(
        graded
    ):
        coords = [(n.lon, n.lat) for n in way.nodes if n.location.valid()]
        yield coords, way.tags["sac_scale"]


def add_grades(session: Session, graded: Graded, dry_run: bool = False) -> dict:
    """Sets it for every full trail. Returns how many trails have each grade."""
    full = CanonicalRoute.parent_id.is_(None)
    ids = session.exec(select(CanonicalRoute.id).where(full)).all()
    counts: dict[Optional[str], int] = dict.fromkeys((*GRADES, None), 0)
    for start in range(0, len(ids), BATCH):
        rows = session.exec(
            select(CanonicalRoute.id, CanonicalRoute.geometry, CanonicalRoute.sac_scale)
            .where(CanonicalRoute.id.in_(ids[start : start + BATCH]))
            .order_by(CanonicalRoute.id)
        ).all()
        for id, geometry, old in rows:
            found = graded.along(to_shape(geometry).coords)
            counts[max(found, key=GRADES.index, default=None)] += 1
            if found != old and not dry_run:
                session.exec(
                    update(CanonicalRoute)
                    .where(CanonicalRoute.id == id)
                    .values(sac_scale=found)
                )
        if not dry_run:
            session.commit()
    return counts
