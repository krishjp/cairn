import argparse
import logging
from sqlalchemy.exc import OperationalError
from app.core.constants import PARKS, DEFAULT_SEED_BBOX
from app.services.osm import (
    OverpassError,
    seed_canonical_routes,
    seed_sample_trails,
)
from app.services.trail_lock import TrailsBusy
from app.enrich_routes import enrich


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

    args = parser.parse_args()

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

    print(f"Starting OSM seeding for bbox: {bbox}...")
    count = seed_canonical_routes(bbox)
    print(f"Done! Seeded {count} routes.")

    print("Starting automated enrichment (Wikipedia/Wikimedia)...")
    enrich()
    print("All tasks complete.")


if __name__ == "__main__":
    main()
