"""
Adds a popular loop that OpenStreetMap has no one entry for, such as up one trail and
down another, along mapped paths:

    python -m app.add_loop "Mt. Baldy Loop" --via 34.2662,-117.6269 --via ... --dry-run

Give the start first, then points in the order walked, close enough together that the
shortest walk between each two is the one meant. The loop goes back to the start.
"""

import argparse
import sys
from typing import Optional

from geoalchemy2.shape import from_shape
from shapely.geometry import LineString
from sqlmodel import Session, select

from app.core.config import settings
from app.core.db import engine
from app.models.models import CanonicalRoute
from app.services.gap_fill import FOOTPATHS, ROADS, MapUnavailable, find_path
from app.services.osm_files import find_map, walkable_ways
from app.services.trail_line import TrailLine

METERS_PER_MILE = 1609.344
# Around the points, for a way that bends out past them
MARGIN_DEGREES = 0.02
# Each leg finds its own spot for a point, which may differ by a rounding
SAME_SPOT_M = 1.0


class LoopError(ValueError):
    pass


def ways_around(via: list[tuple[float, float]]) -> Optional[list]:
    """From a downloaded map file. None to ask the map server, leg by leg."""
    longitudes, latitudes = zip(*via)
    bbox = ",".join(
        f"{value:.4f}"
        for value in (
            min(latitudes) - MARGIN_DEGREES,
            min(longitudes) - MARGIN_DEGREES,
            max(latitudes) + MARGIN_DEGREES,
            max(longitudes) + MARGIN_DEGREES,
        )
    )
    map_file = find_map(bbox)
    return walkable_ways(map_file, bbox, FOOTPATHS + ROADS) if map_file else None


def loop_line(via: list[tuple[float, float]]) -> LineString:
    """Through these (lon, lat) points and back to the first, along mapped ways."""
    if len(via) < 3:
        raise LoopError("A loop needs a start and at least two more points.")
    line: list = []
    ways = ways_around(via)
    for number, (a, b) in enumerate(zip(via, [*via[1:], via[0]]), 1):
        try:
            path = find_path(a, b, ways)
        except MapUnavailable:
            raise LoopError("The map server isn't answering. Try again later.")
        if not path:
            raise LoopError(
                f"No mapped way from point {number} to the next. Add a point between,"
                " or move one onto a path."
            )
        if line and TrailLine.of(LineString([line[-1], path[0]])).length > SAME_SPOT_M:
            raise LoopError(
                f"The ways to and from point {number} don't meet. Move it onto a path."
            )
        line += path[1:] if line else path
    if TrailLine.of(LineString([line[-1], line[0]])).length > SAME_SPOT_M:
        raise LoopError("The ways to and from the start don't meet. Move it.")
    line[-1] = line[0]  # Closed, so that it counts as a loop
    loop = LineString(line)
    if TrailLine.of(loop).length <= SAME_SPOT_M:
        raise LoopError("Those points are all on the same spot.")
    return loop


def add_loop(
    name: str,
    via: list[tuple[float, float]],
    session: Session,
    area: Optional[str] = None,
    aliases: Optional[list[str]] = None,
    dry_run: bool = False,
) -> CanonicalRoute:
    """An import leaves it alone, since OpenStreetMap has no entry for it."""
    if session.exec(select(CanonicalRoute).where(CanonicalRoute.name == name)).first():
        raise LoopError(f"There is already a trail called {name}.")
    line = loop_line(via)
    route = CanonicalRoute(
        name=name,
        geometry=from_shape(line, srid=4326),
        length_m=TrailLine.of(line).length,
        area=area,
        aliases="\n".join(aliases) if aliases else None,
        rating_sigma=settings.RANKING_INITIAL_SIGMA,
    )
    if not dry_run:
        session.add(route)
        session.commit()
    return route


def _point(text: str) -> tuple[float, float]:
    latitude, longitude = (float(value) for value in text.split(","))
    return longitude, latitude


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("name")
    parser.add_argument("--via", type=_point, action="append", required=True)
    parser.add_argument("--area")
    parser.add_argument("--alias", action="append")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    with Session(engine) as session:
        try:
            added = add_loop(
                args.name, args.via, session, args.area, args.alias, args.dry_run
            )
        except LoopError as error:
            sys.exit(str(error))
        miles = added.length_m / METERS_PER_MILE
        verb = "Would add" if args.dry_run else "Added"
        print(f"{verb} {args.name}: a {miles:.1f} mi loop.")
    if not args.dry_run:
        print("Run python -m app.add_elevation for its climb.")
