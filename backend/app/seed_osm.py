import argparse
import logging
from sqlalchemy.exc import OperationalError
from app.core.constants import PARKS, DEFAULT_SEED_BBOX
from app.services.osm import (
    OverpassError,
    fetch_map_data,
    seed_canonical_routes,
    seed_sample_trails,
)
from app.services.preview import preview_import, summary
from app.services.trail_lock import TrailsBusy, changing_trails
from app.enrich_routes import enrich


def preview(bbox: str, all_names: bool) -> None:
    logging.getLogger().setLevel(logging.ERROR)  # The summary has what matters
    with changing_trails():  # Says so now, not after minutes of fetching
        pass
    print("Reading the map, which can take a few minutes...", flush=True)
    data = fetch_map_data(bbox)
    print(f"Trails come from {data.source}.", flush=True)
    print("Trying the import on a copy of your trails...", flush=True)
    found = summary(preview_import(data), all_names)
    print(f"\nPREVIEW. Nothing was changed. An import now would do this:\n\n{found}")
    print("\nDescriptions and photos, which it adds afterwards, aren't in this list.")


def main():
    logging.basicConfig(level=logging.INFO)
    parser = argparse.ArgumentParser(
        description="Seed canonical routes from OSM Overpass API."
    )
    parser.add_argument(
        "--bbox", type=str, help="Bounding box: lat_min,lon_min,lat_max,lon_max"
    )
    parser.add_argument(
        "--park",
        type=str,
        choices=list(PARKS.keys()),
        help="Name of a national/state park to seed",
    )

    parser.add_argument(
        "--sample",
        action="store_true",
        help="Seed a few Yosemite trails with sections from a file, without the network",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Only say what an import would change",
    )
    parser.add_argument(
        "--names", action="store_true", help="With --dry-run, list every trail"
    )

    args = parser.parse_args()
    if args.dry_run and args.sample:
        parser.error("--dry-run needs --park or --bbox")
    if args.names and not args.dry_run:
        parser.error("--names goes with --dry-run")

    try:
        run(args)
    except OverpassError as e:
        raise SystemExit(f"{e} Please try again in a few minutes.")
    except TrailsBusy as e:
        raise SystemExit(str(e))
    except (KeyboardInterrupt, OperationalError) as e:
        why = (
            "Stopped"
            if isinstance(e, KeyboardInterrupt)
            else "The database stopped answering"
        )
        if args.dry_run:
            raise SystemExit(f"\n{why}. Nothing was changed.")
        raise SystemExit(
            f"\n{why}. Trails that were done are saved, and the others are as they "
            "were. Run the same command again to finish."
        )


def run(args: argparse.Namespace) -> None:
    if args.sample:
        count = seed_sample_trails()
        print(f"Done! Seeded {count} sample trails (© OpenStreetMap contributors).")
        return

    bbox = args.bbox
    if args.park:
        bbox = PARKS[args.park]
        print(f"Using predefined bounding box for {args.park}: {bbox}")

    if not bbox:
        # Default to San Francisco
        bbox = DEFAULT_SEED_BBOX
        print(f"No bbox or park specified, defaulting to San Francisco: {bbox}")

    if args.dry_run:
        preview(bbox, args.names)
        return
    print(f"Starting OSM seeding for bbox: {bbox}...")
    count = seed_canonical_routes(bbox)
    print(f"Done! Seeded {count} routes.")

    print("Starting automated enrichment (Wikipedia/Wikimedia)...")
    enrich()
    print("All tasks complete.")


if __name__ == "__main__":
    main()
