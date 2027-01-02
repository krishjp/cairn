"""
Adds the trails to places that only paths without a name lead to, in the areas that were
imported before. Imports do this every time. See services.place_trails.

    python -m app.add_place_trails --dry-run
    python -m app.add_place_trails --bbox 34.15,-118.1,34.4,-117.75

Works through one piece of an area at a time, saving as it goes, so that it takes
little memory and can be stopped and run again.

Needs downloaded map files, and leaves areas without one alone. Run add_full_hikes,
add_places and add_elevation afterwards.
"""

import argparse
import logging
import math
import sys
from typing import Optional

from sqlmodel import Session, select

from app.models.models import ImportedArea
from app.services.approaches import PathNetwork
from app.services.areas import read_areas, set_areas
from app.services.osm import EDGE_DEGREES, import_trails, osm_element_to_line
from app.services.osm_files import MapFileError, find_map, read_map, trails_to_places
from app.services.place_trails import not_on_the_way, place_id
from app.services.trail_line import TrailLine
from app.services.trail_lock import TrailsBusy, changing_trails

METERS_PER_MILE = 1609.344
# Degrees: a city's whole area at once takes more memory than there is
PIECE = 0.5
logger = logging.getLogger(__name__)


def pieces(bbox: str) -> list[str]:
    """A box cut into ones small enough to read."""
    south, west, north, east = (float(value) for value in bbox.split(","))
    rows = max(1, math.ceil(round((north - south) / PIECE, 6)))
    columns = max(1, math.ceil(round((east - west) / PIECE, 6)))
    high, wide = (north - south) / rows, (east - west) / columns
    return [
        ",".join(
            f"{round(value, 7)}"
            for value in (
                south + y * high,
                west + x * wide,
                south + (y + 1) * high,
                west + (x + 1) * wide,
            )
        )
        for y in range(rows)
        for x in range(columns)
    ]


def add_place_trails(
    session: Session, dry_run: bool = False, bbox: Optional[str] = None
) -> int:
    """
    In the areas imported before, or in one box. Lists each one, and returns how many
    there are.
    """
    if bbox:
        areas = [bbox]
    else:
        imported = session.exec(select(ImportedArea)).all()
        areas = sorted(f"{a.south},{a.west},{a.north},{a.east}" for a in imported)
    session.commit()  # Holds nothing in the database during the slow part
    boxes = [piece for area in areas for piece in pieces(area)]
    saved: dict[int, dict] = {}
    for number, piece in enumerate(boxes, 1):
        # Reading takes a while, so say how far it is
        print(f"Piece {number} of {len(boxes)}: {piece}", file=sys.stderr, flush=True)
        map_file = find_map(piece)
        if not map_file:
            continue
        try:
            trails = trails_to_places(map_file, piece)
            # Not one that is on the way to a trail already saved, or to another here
            kept = not_on_the_way([*saved.values(), *trails])
            kept_ids = {place_id(t) for t in kept} - saved.keys()
            new = [t for t in trails if place_id(t) in kept_ids]
            if not new:
                continue
            if not dry_run:
                found = read_map(map_file, piece, EDGE_DEGREES, False)
        except MapFileError as e:
            logger.error(f"{piece}: {e} Run this again once it can be read.")
            continue
        if not dry_run:
            ways = found.routes + found.paths + found.links + new
            network = PathNetwork(ways, found.access, piece)
            import_trails(new, found.context, session, network)
            parks = read_areas(found.areas)
            set_areas(parks, piece, session, not found.cut_off_areas)
            session.commit()
        saved |= {place_id(t): t for t in new}
        for trail in new:
            line = TrailLine.of(osm_element_to_line(trail))
            lon, lat = line.point_at(line.length)
            print(
                f"{place_id(trail)} | {trail['tags']['name']} | "
                f"{line.length / METERS_PER_MILE:.1f} mi | {lat:.4f},{lon:.4f}",
                flush=True,
            )
    return len(saved)


def main() -> None:
    logging.basicConfig(level=logging.ERROR)
    parser = argparse.ArgumentParser(description="Add trails to places.")
    parser.add_argument("--dry-run", action="store_true", help="Only list them")
    parser.add_argument("--bbox", help="Only this box: south,west,north,east")
    args = parser.parse_args()
    try:
        with changing_trails() as connection, Session(connection) as session:
            count = add_place_trails(session, args.dry_run, args.bbox)
    except TrailsBusy as e:
        sys.exit(str(e))
    print(f"{count} {'would be ' if args.dry_run else ''}added or updated")


if __name__ == "__main__":
    main()
