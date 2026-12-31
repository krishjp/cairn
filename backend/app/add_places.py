"""
Adds the town and state each trail starts in, from OpenStreetMap (© OpenStreetMap
contributors, ODbL). Each trail is saved when it's done, so this can be stopped and run
again.
"""

import sys
import time

import requests
from geoalchemy2.shape import to_shape
from sqlmodel import Session, func, select

from app.core.db import engine
from app.models.models import CanonicalRoute

URL = "https://nominatim.openstreetmap.org/reverse"
HEADERS = {"User-Agent": "Ometto-Project/1.0"}
# The service's rule: no more than one request a second
PAUSE_S = 1.1
MAX_FAILURES = 3
# Trails that start this near each other, in degrees, are taken to be in the same town:
# about 1 km. Many share a trailhead, and asking for each took most of an import's time
SAME_TOWN = 0.01


def place_of(address: dict) -> tuple[str | None, str | None]:
    """The town and the state, or the country where there is no state."""
    town = next(
        (address[k] for k in ("city", "town", "village", "county") if address.get(k)),
        None,
    )
    return town, address.get("state") or address.get("country")


def look_up(lat: float, lon: float) -> tuple[str | None, str | None]:
    response = requests.get(
        URL,
        params={
            "lat": f"{lat:.4f}",
            "lon": f"{lon:.4f}",
            "format": "jsonv2",
            "zoom": 10,
            "accept-language": "en",
        },
        headers=HEADERS,
        timeout=30,
    )
    response.raise_for_status()
    return place_of(response.json().get("address", {}))


def place_nearby(
    lat: float, lon: float, session: Session, shared: set[int]
) -> tuple[str | None, str] | None:
    """
    The town and state of a trail that starts close by, if one is known. Not of the
    `shared` ones, which have another's, or a town would spread from trail to trail.
    """
    here = func.ST_SetSRID(func.ST_MakePoint(lon, lat), 4326)
    start = func.ST_StartPoint(CanonicalRoute.geometry)
    return session.exec(
        select(CanonicalRoute.town, CanonicalRoute.region)
        .where(
            CanonicalRoute.region.is_not(None),
            CanonicalRoute.id.not_in(shared),
            CanonicalRoute.geometry.op("&&")(func.ST_Expand(here, SAME_TOWN)),
            func.ST_DWithin(start, here, SAME_TOWN),
        )
        .order_by(func.ST_Distance(start, here), CanonicalRoute.id)
        .limit(1)
    ).first()


def add_places(session: Session) -> bool:
    """Whether there was an answer for every trail."""
    todo = session.exec(
        select(CanonicalRoute.id)
        .where(CanonicalRoute.region.is_(None))
        .order_by(CanonicalRoute.id)
    ).all()
    print(f"{len(todo)} trails to do")
    added = failed = in_a_row = 0
    shared: set[int] = set()
    for number, route_id in enumerate(todo, 1):
        route = session.get(CanonicalRoute, route_id)
        if not route:
            continue
        lon, lat = to_shape(route.geometry).coords[0]
        if known := place_nearby(lat, lon, session, shared):
            route.town, route.region = known
            session.add(route)
            session.commit()
            shared.add(route_id)
            continue
        session.commit()  # Holds nothing in the database while waiting
        try:
            town, region = look_up(lat, lon)
        except requests.RequestException as e:
            failed += 1
            in_a_row += 1
            print(f"[{number}/{len(todo)}] {route_id}: no answer ({type(e).__name__})")
            if in_a_row == MAX_FAILURES:
                print("Stopping: OpenStreetMap isn't answering")
                break
        else:
            in_a_row = 0
            route = session.get(CanonicalRoute, route_id)
            if route and region:
                route.town, route.region = town, region
                session.add(route)
                session.commit()
                added += 1
            print(f"[{number}/{len(todo)}] {route_id}: {town}, {region}", flush=True)
        time.sleep(PAUSE_S)
    print(f"Added {added}, {len(shared)} as for a trail nearby, no answer for {failed}")
    return not failed


if __name__ == "__main__":
    with Session(engine) as session:
        sys.exit(0 if add_places(session) else 1)
