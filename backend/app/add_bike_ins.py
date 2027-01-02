"""
Works out how far it is to ride to the trails that cars can't get to. See
services.bike_in. Look through what it lists before saving it: where a road is walked
from a gate, it can be wrong.

    python -m app.add_bike_ins --dry-run
    python -m app.add_bike_ins --bbox 48.1,-121.9,48.25,-121.6

Needs the map file of the area: see app.get_map.
"""

import argparse
import logging
import sys
from typing import Optional

from sqlmodel import Session, select

from app.add_place_trails import pieces
from app.models.models import ImportedArea
from app.services.bike_in import set_bike_ins
from app.services.osm_files import MapFileError, find_map
from app.services.trail_lock import TrailsBusy, changing_trails

logger = logging.getLogger(__name__)

METERS_PER_MILE = 1609.344


def add_bike_ins(
    session: Session, dry_run: bool = False, bbox: Optional[str] = None
) -> int:
    """In the areas imported before, or in one box. Returns how many trails changed."""
    if bbox:
        areas = [bbox]
    else:
        imported = session.exec(select(ImportedArea)).all()
        areas = sorted(f"{a.south},{a.west},{a.north},{a.east}" for a in imported)
    changed: set[int] = set()
    for piece in [piece for area in areas for piece in pieces(area)]:
        map_file = find_map(piece)
        if not map_file:
            continue
        try:
            trails = set_bike_ins(map_file, piece, session, dry_run)
        except MapFileError as e:
            logger.error(f"{piece}: {e}")
            continue
        for trail, ride in trails:
            if trail.id in changed:
                continue
            changed.add(trail.id)
            how = f"{ride / METERS_PER_MILE:.1f} mi bike in" if ride else "no bike in"
            print(f"{trail.id} | {trail.name} | {how}", flush=True)
        session.commit()
    return len(changed)


def main() -> None:
    logging.basicConfig(level=logging.ERROR)
    parser = argparse.ArgumentParser(description="Add the rides to trails.")
    parser.add_argument("--dry-run", action="store_true", help="Only list them")
    parser.add_argument("--bbox", help="Only this box: south,west,north,east")
    args = parser.parse_args()
    try:
        with changing_trails() as connection, Session(connection) as session:
            count = add_bike_ins(session, args.dry_run, args.bbox)
    except TrailsBusy as e:
        sys.exit(str(e))
    print(f"{count} {'would be ' if args.dry_run else ''}changed")


if __name__ == "__main__":
    main()
