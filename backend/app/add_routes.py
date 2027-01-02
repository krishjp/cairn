"""
Adds ways to peaks, viewpoints and waterfalls that no trail takes yet.

    python -m app.add_routes --bbox 48.1,-121.9,48.25,-121.6 --dry-run

Needs the map file of the area: see app.get_map. Areas and climbs are filled in
afterwards by app.add_areas, app.add_places and app.add_elevation.
"""

import argparse
import logging
import sys

from sqlmodel import Session

from app.services.osm_files import find_map
from app.services.place_routes import find_routes, save
from app.services.trail_lock import TrailsBusy, changing_trails

METERS_PER_MILE = 1609.344


def add_routes(session: Session, bbox: str, dry_run: bool = False) -> int:
    map_file = find_map(bbox)
    if not map_file:
        sys.exit(f"No map file for {bbox}")
    found = find_routes(map_file, bbox, session)
    for new in found:
        ride = new.route.ride_m
        bike = f", {ride / METERS_PER_MILE:.1f} mi bike in" if ride else ""
        lon, lat = new.goal.at
        print(
            f"{new.name} | {new.route.walk_m / METERS_PER_MILE:.1f} mi{bike} | "
            f"{lat:.4f},{lon:.4f}"
        )
        if not dry_run:
            save(new, session)
    if not dry_run:
        session.commit()
    return len(found)


def main() -> None:
    logging.basicConfig(level=logging.ERROR)
    parser = argparse.ArgumentParser(description="Add ways to places.")
    parser.add_argument("--bbox", required=True, help="south,west,north,east")
    parser.add_argument("--dry-run", action="store_true", help="Only list them")
    args = parser.parse_args()
    try:
        with changing_trails() as connection, Session(connection) as session:
            count = add_routes(session, args.bbox, args.dry_run)
    except TrailsBusy as e:
        sys.exit(str(e))
    print(f"{count} {'would be ' if args.dry_run else ''}added")


if __name__ == "__main__":
    main()
