"""
Takes trails on to the viewpoint or waterfall just past their end. See
services.last_stretch.

    python -m app.add_last_stretches --dry-run
    python -m app.add_last_stretches --only 123 456
"""

import argparse
import sys

from sqlmodel import Session

from app.services.last_stretch import add_stretches
from app.services.trail_lock import TrailsBusy, changing_trails

METERS_PER_MILE = 1609.344


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Take trails on to the viewpoint or waterfall past their end."
    )
    parser.add_argument("--dry-run", action="store_true", help="Only list them")
    parser.add_argument("--only", type=int, nargs="+", help="Ids of the trails")
    args = parser.parse_args()
    try:
        with changing_trails() as connection, Session(connection) as session:
            found = add_stretches(session, args.dry_run, set(args.only or ()))
    except TrailsBusy as e:
        sys.exit(str(e))
    for trail in found:
        print(
            f"{trail.route_id} | {trail.name} | {trail.area or ''} | "
            f"{trail.old_m / METERS_PER_MILE:.2f} mi + {trail.stretch.length_m:.0f} m | "
            f"{trail.stretch.place.kind} {trail.stretch.place.name}"
        )
    print(f"{len(found)} {'would be ' if args.dry_run else ''}longer")
    if found and not args.dry_run:
        print("Run python -m app.add_elevation for their climb.")


if __name__ == "__main__":
    main()
