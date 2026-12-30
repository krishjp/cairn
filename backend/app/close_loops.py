"""
Closes loops that have a gap on the map, where the way back is clear. See services.loops.

    python -m app.close_loops --dry-run
    python -m app.close_loops --only 123 456
"""

import argparse
import sys
from collections import Counter

from sqlmodel import Session

from app.services.loops import close_loops
from app.services.trail_lock import TrailsBusy, changing_trails

METERS_PER_MILE = 1609.344


def main() -> None:
    parser = argparse.ArgumentParser(description="Close loops with a gap.")
    parser.add_argument("--dry-run", action="store_true", help="Only list them")
    parser.add_argument(
        "--only", type=int, nargs="+", help="Ids of the trails to close"
    )
    args = parser.parse_args()
    try:
        with changing_trails() as connection, Session(connection) as session:
            loops = close_loops(session, None, args.dry_run, set(args.only or ()))
    except TrailsBusy as e:
        sys.exit(str(e))
    closed = [loop for loop in loops if loop.way]
    for loop in closed:
        old, back = (m / METERS_PER_MILE for m in (loop.old_m, loop.way.length_m))
        along = ", ".join(loop.way.along) or "paths without a name"
        print(
            f"{loop.route_id} | {loop.name} | {loop.area or ''} | "
            f"{old:.1f} mi + {back:.1f} mi back | {along}"
        )
    print(f"{len(closed)} {'would be ' if args.dry_run else ''}closed")
    for why, count in Counter(loop.why_not for loop in loops if not loop.way).items():
        print(f"{count} left alone: {why}")


if __name__ == "__main__":
    main()
