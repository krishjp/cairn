"""
Loads the trails of an area and everything we know how to get about them: the map, the
official trails to compare with, parks, descriptions, photos, towns, climbs, notices and
closures. Each step saves as it goes and skips what is done, so run it again to finish.

    python -m app.load_region --park zion
    python -m app.load_region --bbox 51.0,-116.6,51.5,-115.9 \\
        --map north-america/canada/alberta
"""

import argparse
import json
import logging
import sys
from typing import Callable

from sqlmodel import Session, func, select

from app.add_article_views import add_article_views
from app.add_elevation import add_elevation
from app.add_places import add_places
from app.services.approaches import add_full_hikes
from app.check_closures import check_closures
from app.core.constants import PARKS
from app.core.db import engine
from app.enrich_routes import enrich
from app.get_map import get_map
from app.load_notices import STARTER_FILE, load_notices
from app.models.models import CanonicalRoute, TrailElevation
from app.seed_osm import preview
from app.services.loops import UNREAD, close_loops
from app.services.osm import seed_canonical_routes


def steps(bbox: str, map_region: str | None) -> list[tuple[str, Callable]]:
    """In the order they depend on each other. A step that returns False wasn't whole."""

    def with_session(step: Callable[[Session], object]) -> Callable:
        def run():
            with Session(engine) as session:
                return step(session)

        return run

    def all_loops(session: Session) -> bool:
        return all(loop.why_not != UNREAD for loop in close_loops(session, bbox))

    download = [("map file", lambda: get_map(map_region))] if map_region else []
    return download + [
        # Also sets where trails start, their parks, and what the official maps differ on
        ("trails, parks and official maps", lambda: seed_canonical_routes(bbox)),
        # With a downloaded map file only
        ("loops", with_session(all_loops)),
        ("full hikes", with_session(lambda s: add_full_hikes(s) and None)),
        ("descriptions and photos", lambda: enrich(only_new=True)),
        ("article views", with_session(lambda s: add_article_views(s, only_new=True))),
        ("towns and states", with_session(add_places)),
        ("climbs", with_session(add_elevation)),
        (
            "notices",
            with_session(
                lambda s: load_notices(json.loads(STARTER_FILE.read_text()), s) and None
            ),
        ),
        ("closures", with_session(check_closures)),
    ]


def run_steps(todo: list[tuple[str, Callable]]) -> list[str]:
    """The names of the steps that didn't finish. One source down doesn't stop others."""
    unfinished = []
    for number, (name, step) in enumerate(todo, 1):
        print(f"\n== {number}/{len(todo)} {name}", flush=True)
        try:
            if step() is False:
                unfinished.append(name)
        except Exception as e:
            logging.getLogger(__name__).exception(name)
            print(f"Failed: {e}")
            unfinished.append(name)
    return unfinished


def coverage(after_id: int, session: Session) -> str:
    """What the trails added by this run have."""
    new = session.exec(
        select(CanonicalRoute).where(
            CanonicalRoute.id > after_id, CanonicalRoute.parent_id.is_(None)
        )
    ).all()
    climbs = set(session.exec(select(TrailElevation.route_id)).all())
    counts = {
        "a park": sum(bool(t.area) for t in new),
        "a town or state": sum(bool(t.region) for t in new),
        "a description": sum(bool(t.description) for t in new),
        "photos": sum(bool(t.images) for t in new),
        "a climb": sum(t.id in climbs for t in new),
    }
    lines = [f"{len(new)} new trails"]
    if new:
        lines += [f"  {count} have {what}" for what, count in counts.items()]
    return "\n".join(lines)


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    parser = argparse.ArgumentParser(
        description="Load an area's trails and their data."
    )
    area = parser.add_mutually_exclusive_group(required=True)
    area.add_argument("--park", choices=sorted(PARKS))
    area.add_argument("--bbox", help="lat_min,lon_min,lat_max,lon_max")
    parser.add_argument(
        "--map",
        help="Download this Geofabrik region first, such as "
        "north-america/us/utah, instead of asking the busy public server",
    )
    parser.add_argument(
        "--dry-run", action="store_true", help="Only say what would change on the map"
    )
    args = parser.parse_args()
    bbox = PARKS[args.park] if args.park else args.bbox
    if args.dry_run:
        preview(bbox, all_names=False)
        return

    with Session(engine) as session:
        last_id = session.exec(select(func.max(CanonicalRoute.id))).one() or 0
    unfinished = run_steps(steps(bbox, args.map))
    with Session(engine) as session:
        print(f"\n{coverage(last_id, session)}")
    if unfinished:
        print(f"Not finished: {', '.join(unfinished)}. Run this again to finish.")
        sys.exit(1)


if __name__ == "__main__":
    main()
