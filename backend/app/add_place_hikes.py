"""
Adds the hikes to peaks, viewpoints and waterfalls that are a real walk off a trail. See
services.place_hikes.

    python -m app.add_place_hikes --dry-run --area "Angeles National Forest"

Needs downloaded map files. Run add_places, add_sac_scale and add_elevation afterwards.
"""

import argparse
import logging
import sys

from sqlmodel import Session

from app.services.place_hikes import add_place_hikes
from app.services.trail_line import geodesic_length
from app.services.trail_lock import TrailsBusy, changing_trails

METERS_PER_MILE = 1609.344
FEET_PER_METRE = 3.28084


def main() -> None:
    logging.basicConfig(level=logging.ERROR)
    parser = argparse.ArgumentParser(description="Add hikes to places.")
    parser.add_argument("--dry-run", action="store_true", help="Only list them")
    parser.add_argument("--area", help="Only the trails of this park or forest")
    args = parser.parse_args()
    try:
        with changing_trails() as connection, Session(connection) as session:
            hikes = add_place_hikes(session, args.dry_run, args.area)
    except TrailsBusy as e:
        sys.exit(str(e))
    for hike in hikes:
        total = geodesic_length(hike.points)
        lat, lon = hike.points[-1][1], hike.points[-1][0]
        print(
            f"{hike.name} | {total / METERS_PER_MILE:.1f} mi | "
            f"{(total - hike.walk_in_m - hike.base_m) * FEET_PER_METRE:.0f} ft off "
            f"trail {hike.base.id}, {hike.walk_in_m * FEET_PER_METRE:.0f} ft walk in "
            f"| {lat:.4f},{lon:.4f}"
        )
    print(f"{len(hikes)} {'would be ' if args.dry_run else ''}added")


if __name__ == "__main__":
    main()
