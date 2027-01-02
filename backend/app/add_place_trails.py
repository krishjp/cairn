"""
Adds the trails to places that only paths without a name lead to, in the areas that were
imported before. Imports do this every time. See services.place_trails.

    python -m app.add_place_trails --dry-run

Needs downloaded map files, and leaves areas without one alone. Run add_full_hikes,
add_places and add_elevation afterwards.
"""

import argparse
import logging
import sys
from pathlib import Path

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
logger = logging.getLogger(__name__)


def add_place_trails(session: Session, dry_run: bool = False) -> int:
    """Lists each one, and returns how many there are."""
    areas = session.exec(select(ImportedArea)).all()
    boxes = sorted(f"{a.south},{a.west},{a.north},{a.east}" for a in areas)
    session.commit()  # Holds nothing in the database during the slow part
    # All areas first: a place in one can be on the way to one in the next
    read: list[tuple[str, Path, list]] = []
    for number, bbox in enumerate(boxes, 1):
        # Reading takes a while, so say how far it is
        print(f"Area {number} of {len(boxes)}: {bbox}", file=sys.stderr, flush=True)
        map_file = find_map(bbox)
        if not map_file:
            continue
        try:
            read.append((bbox, map_file, trails_to_places(map_file, bbox)))
        except MapFileError as e:
            logger.error(e)
    imported: dict[int, dict] = {}
    for number, (bbox, map_file, trails) in enumerate(read):
        # Only those saved or still to come count as passing a place, so that a trail
        # isn't dropped for one in an area that couldn't be read
        every = dict(imported)
        for _, _, others in read[number:]:
            for trail in others:
                every.setdefault(place_id(trail), trail)
        kept = {place_id(t) for t in not_on_the_way(list(every.values()))}
        new = [t for t in trails if place_id(t) in kept and place_id(t) not in imported]
        if not new:
            continue
        if not dry_run:
            # Where they start and what they pass takes all of the area
            try:
                found = read_map(map_file, bbox, EDGE_DEGREES)
            except MapFileError as e:
                logger.error(f"{e} Run this again once it can be read.")
                continue
            ways = found.routes + found.paths + found.links + new
            network = PathNetwork(ways, found.access, bbox)
            import_trails(new, found.context, session, network)
            parks = read_areas(found.areas)
            set_areas(parks, bbox, session, not found.cut_off_areas)
            session.commit()
        imported |= {place_id(t): t for t in new}
        for trail in new:
            line = TrailLine.of(osm_element_to_line(trail))
            lon, lat = line.point_at(line.length)
            print(
                f"{place_id(trail)} | {trail['tags']['name']} | "
                f"{line.length / METERS_PER_MILE:.1f} mi | {lat:.4f},{lon:.4f}",
                flush=True,
            )
    return len(imported)


def main() -> None:
    logging.basicConfig(level=logging.ERROR)
    parser = argparse.ArgumentParser(description="Add trails to places.")
    parser.add_argument("--dry-run", action="store_true", help="Only list them")
    args = parser.parse_args()
    try:
        with changing_trails() as connection, Session(connection) as session:
            count = add_place_trails(session, args.dry_run)
    except TrailsBusy as e:
        sys.exit(str(e))
    print(f"{count} {'would be ' if args.dry_run else ''}added or updated")


if __name__ == "__main__":
    main()
