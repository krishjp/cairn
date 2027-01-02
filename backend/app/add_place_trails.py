"""
Adds the trails to places that only paths without a name lead to, in the areas that were
imported before. Imports do this every time. See services.place_trails.

    python -m app.add_place_trails --dry-run
    python -m app.add_place_trails --bbox 34.15,-118.1,34.4,-117.75

Works through one piece of an area at a time, each in a process of its own, saving as
it goes. A piece that runs out of memory doesn't stop the rest, and the command can be
stopped and run again.

Needs downloaded map files, and leaves areas without one alone. Run add_full_hikes,
add_places and add_elevation afterwards.
"""

import argparse
import logging
import math
import subprocess
import sys
from typing import Optional

from geoalchemy2.shape import to_shape
from sqlmodel import Session, func, select

from app.core.db import engine
from app.models.models import CanonicalRoute, ImportedArea
from app.services.approaches import PathNetwork
from app.services.areas import read_areas, set_areas
from app.services.osm import EDGE_DEGREES, import_trails, osm_element_to_line
from app.services.osm_files import MapFileError, find_map, read_map, trails_to_places
from app.services.place_trails import FIRST_ID, not_on_the_way, place_id
from app.services.trail_line import TrailLine
from app.services.trail_lock import TrailsBusy, changing_trails

METERS_PER_MILE = 1609.344
# Degrees: a city's whole area at once takes more memory than there is
PIECE = 0.25
# And this far past it, trails saved before count as passing its places
AROUND = 0.1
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


def boxes_of(session: Session, bbox: Optional[str]) -> list[str]:
    """The pieces of the areas imported before, or of one box."""
    if bbox:
        areas = [bbox]
    else:
        imported = session.exec(select(ImportedArea)).all()
        areas = sorted(f"{a.south},{a.west},{a.north},{a.east}" for a in imported)
    return [piece for area in areas for piece in pieces(area)]


def _saved_near(piece: str, session: Session) -> dict[int, dict]:
    """The trails to places saved before around a piece, by their place."""
    south, west, north, east = (float(value) for value in piece.split(","))
    around = func.ST_MakeEnvelope(
        west - AROUND, south - AROUND, east + AROUND, north + AROUND, 4326
    )
    rows = session.exec(
        select(CanonicalRoute.osm_id, CanonicalRoute.geometry).where(
            CanonicalRoute.osm_id <= -FIRST_ID,
            CanonicalRoute.is_inactive.is_not(True),
            func.ST_Intersects(CanonicalRoute.geometry, around),
        )
    ).all()
    found = {}
    for osm_id, geometry in rows:
        points = [{"lon": p[0], "lat": p[1]} for p in to_shape(geometry).coords]
        trail = {"id": osm_id, "members": [{"geometry": points}]}
        trail["at"] = (points[-1]["lon"], points[-1]["lat"])
        found[place_id(trail)] = trail
    return found


def add_place_trails(
    session: Session,
    dry_run: bool = False,
    bbox: Optional[str] = None,
    failed: Optional[list[str]] = None,
) -> int:
    """
    In the areas imported before, or in one box. Lists each one, and returns how many
    there are. Pieces that couldn't be read are added to `failed`.
    """
    boxes = boxes_of(session, bbox)
    saved: dict[int, dict] = {}
    for number, piece in enumerate(boxes, 1):
        # Reading takes a while, so say how far it is
        print(f"Piece {number} of {len(boxes)}: {piece}", file=sys.stderr, flush=True)
        map_file = find_map(piece)
        if not map_file:
            continue
        before = _saved_near(piece, session)
        session.commit()  # Holds nothing in the database during the slow part
        try:
            trails = trails_to_places(map_file, piece)
            # Not one that is on the way to a trail already saved, or to another here
            here = {place_id(t) for t in trails}
            passing = {id: t for id, t in {**before, **saved}.items() if id not in here}
            kept = not_on_the_way([*passing.values(), *trails])
            kept_ids = {place_id(t) for t in kept} - saved.keys()
            new = [t for t in trails if place_id(t) in kept_ids]
            if not new:
                continue
            if not dry_run:
                found = read_map(map_file, piece, EDGE_DEGREES)
        except MapFileError as e:
            logger.error(f"{piece}: {e}")
            if failed is not None:
                failed.append(piece)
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


def _each_apart(boxes: list[str], dry_run: bool) -> list[str]:
    """
    Runs the command for each piece by itself, so that none of the memory one takes is
    still held for the next. Returns those that failed.
    """
    failed = []
    listed: set[str] = set()
    for number, piece in enumerate(boxes, 1):
        print(f"Piece {number} of {len(boxes)}", file=sys.stderr, flush=True)
        # With "=", or a box south of the equator reads as an option
        command = [sys.executable, "-m", "app.add_place_trails", f"--bbox={piece}"]
        if dry_run:
            # Nothing is saved, so only this can tell that two pieces found one trail
            ran = subprocess.run(
                command + ["--dry-run"], stdout=subprocess.PIPE, text=True
            )
            for line in ran.stdout.splitlines():
                place, bar, _ = line.partition(" | ")
                if bar and place not in listed:
                    listed.add(place)
                    print(line, flush=True)
        else:
            ran = subprocess.run(command)
        if ran.returncode:
            failed.append(piece)
    if dry_run:
        print(f"{len(listed)} would be added or updated")
    return failed


def main() -> None:
    logging.basicConfig(level=logging.ERROR)
    parser = argparse.ArgumentParser(description="Add trails to places.")
    parser.add_argument("--dry-run", action="store_true", help="Only list them")
    parser.add_argument("--bbox", help="Only this box: south,west,north,east")
    args = parser.parse_args()
    with Session(engine) as session:
        boxes = boxes_of(session, args.bbox)
    if len(boxes) > 1:
        failed = _each_apart(boxes, args.dry_run)
        print(f"{len(boxes) - len(failed)} of {len(boxes)} pieces done")
        for piece in failed:
            print(f"Failed: {piece}. Run again with --bbox={piece}")
        sys.exit(1 if failed else 0)
    failed = []
    try:
        with changing_trails() as connection, Session(connection) as session:
            count = add_place_trails(session, args.dry_run, args.bbox, failed)
    except TrailsBusy as e:
        sys.exit(str(e))
    print(f"{count} {'would be ' if args.dry_run else ''}added or updated")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
