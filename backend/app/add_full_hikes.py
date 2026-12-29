"""
Adds the whole hike for trails that start partway along another, where the way there is
clear. See services.approaches.add_full_hikes.

    python -m app.add_full_hikes --dry-run
"""

import argparse

from sqlmodel import Session

from app.core.db import engine
from app.services.approaches import add_full_hikes


def main() -> None:
    parser = argparse.ArgumentParser(description="Add full hikes.")
    parser.add_argument("--dry-run", action="store_true", help="Only list them")
    args = parser.parse_args()
    with Session(engine) as session:
        names = add_full_hikes(session, args.dry_run)
    print("\n".join(names))
    print(f"{len(names)} {'would be ' if args.dry_run else ''}added")


if __name__ == "__main__":
    main()
