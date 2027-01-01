"""
Adds how hard the map says each trail's paths are, from the downloaded map files. New
trails get it when they are imported. See services.sac_scale.

    python -m app.add_sac_scale --dry-run
    python -m app.add_sac_scale
"""

import argparse
import sys
from itertools import chain

import shapely
from sqlmodel import Session

from app.services import osm_files
from app.services.sac_scale import Graded, add_grades, read_ways
from app.services.trail_lock import TrailsBusy, changing_trails


def main() -> None:
    parser = argparse.ArgumentParser(description="Add the SAC scale of trails.")
    parser.add_argument("--dry-run", action="store_true", help="Only count them")
    args = parser.parse_args()
    outlines = {
        outline.with_name(outline.stem + osm_files.MAP_SUFFIX): outline
        for outline in osm_files.MAPS.glob(f"*{osm_files.OUTLINE_SUFFIX}")
    }
    files = [map_file for map_file in sorted(outlines) if map_file.exists()]
    if not files:
        sys.exit("There are no downloaded maps. Get one with app.get_map.")
    graded = Graded(chain.from_iterable(map(read_ways, files)))
    area = shapely.union_all([osm_files.read_outline(outlines[f]) for f in files])
    try:
        with changing_trails() as connection, Session(connection) as session:
            counts = add_grades(session, graded, area, args.dry_run)
    except TrailsBusy as e:
        sys.exit(str(e))
    print("Trails by their hardest part:")
    for grade, count in counts.items():
        print(f"{count:7} {grade or 'not graded on the map'}")
    print("Nothing was changed." if args.dry_run else "Done.")


if __name__ == "__main__":
    main()
