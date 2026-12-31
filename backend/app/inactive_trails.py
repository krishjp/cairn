"""
Hides trails that are out of use, or not for walks, from search and lists. Their pages, hikes and ratings
stay. Imports hide new ones themselves, and leave alone those that were shown here.

    python -m app.inactive_trails --dry-run     by name, such as "(Abandoned)"
    python -m app.inactive_trails --bikes-and-skis --dry-run     by the downloaded maps
    python -m app.inactive_trails --hide 123
    python -m app.inactive_trails --show 456
"""

import argparse

from sqlmodel import Session, select

from app.core.db import engine
from app.models.models import CanonicalRoute
from app.services.hiding import bikes_and_skis
from app.services.trail_rules import is_inactive_name


def hide_by_name(session: Session, dry_run: bool = False) -> list[CanonicalRoute]:
    routes = session.exec(
        select(CanonicalRoute)
        .where(CanonicalRoute.parent_id.is_(None), CanonicalRoute.is_inactive.is_(None))
        .order_by(CanonicalRoute.name)
    ).all()
    found = [r for r in routes if is_inactive_name(r.map_name or r.name)]
    if not dry_run:
        for route in found:
            route.is_inactive = True
            session.add(route)
        session.flush()
    return found


def main() -> None:
    parser = argparse.ArgumentParser(description="Hide trails that are out of use.")
    parser.add_argument("--dry-run", action="store_true", help="Only list them")
    parser.add_argument(
        "--bikes-and-skis",
        action="store_true",
        help="Hide those that the downloaded maps say are for bikes, skis or staff",
    )
    parser.add_argument("--hide", type=int, nargs="+", help="Ids of trails to hide")
    parser.add_argument("--show", type=int, nargs="+", help="Ids of trails to show")
    args = parser.parse_args()
    with Session(engine) as session:
        if args.hide or args.show:
            for ids, is_inactive in ((args.hide, True), (args.show, False)):
                for id in ids or []:
                    route = session.get(CanonicalRoute, id)
                    if not route:
                        print(f"There is no trail {id}")
                        continue
                    route.is_inactive = is_inactive
                    session.add(route)
                    print(f"{'Hid' if is_inactive else 'Shown'}: {route.name}")
        elif args.bikes_and_skis:
            found = bikes_and_skis(session)
            for route, why in found:
                print(f"{route.id} | {route.name} | {route.region or ''} | {why}")
                if not args.dry_run:
                    route.is_inactive = True
                    session.add(route)
            print(f"{len(found)} {'would be ' if args.dry_run else ''}hidden")
        else:
            found = hide_by_name(session, args.dry_run)
            for route in found:
                print(f"{route.id} | {route.name} | {route.area or ''}")
            print(f"{len(found)} {'would be ' if args.dry_run else ''}hidden")
        if not args.dry_run:
            session.commit()


if __name__ == "__main__":
    main()
