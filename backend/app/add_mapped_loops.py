"""
Adds loops that are mapped as hiking routes near our trails, but outside the areas that
were imported. Uses the downloaded map files.

    python -m app.add_mapped_loops --dry-run
    python -m app.add_mapped_loops --only 16118738

Then add_areas, add_places and add_elevation fill in the rest.
"""

import argparse
import logging
import sys

from sqlmodel import Session

from app.services.loops import mapped_loops
from app.services.osm import import_trails, osm_element_to_line
from app.services.osm_files import MAP_SUFFIX, MAPS
from app.services.trail_line import TrailLine
from app.services.trail_lock import TrailsBusy, changing_trails

METERS_PER_MILE = 1609.344


def main() -> None:
    logging.basicConfig(level=logging.ERROR)
    parser = argparse.ArgumentParser(description="Add mapped loops.")
    parser.add_argument("--dry-run", action="store_true", help="Only list them")
    parser.add_argument(
        "--only", type=int, nargs="+", help="OpenStreetMap relation ids"
    )
    args = parser.parse_args()
    try:
        with changing_trails() as connection, Session(connection) as session:
            found = mapped_loops(session, sorted(MAPS.glob(f"*{MAP_SUFFIX}")))
            if args.only:
                found = [e for e in found if e["id"] in args.only]
            for element in found:
                trail = TrailLine.of(osm_element_to_line(element))
                lon, lat = trail.point_at(0)
                print(
                    f"{element['id']} | {element['tags']['name']} | "
                    f"{trail.length / METERS_PER_MILE:.1f} mi | {trail.shape} | "
                    f"{lat:.4f},{lon:.4f}"
                )
            if args.dry_run:
                print(f"{len(found)} would be added")
            else:
                print(f"{import_trails(found, None, session)} added")
    except TrailsBusy as e:
        sys.exit(str(e))


if __name__ == "__main__":
    main()
