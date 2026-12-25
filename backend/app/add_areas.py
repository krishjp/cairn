"""
Adds the park or forest that each trail is in, and checks those that have one again.
Trails near each other are done together and saved, so this can be stopped and run again.
"""

import sys

from sqlmodel import Session, func, select

from app.models.models import CanonicalRoute
from app.services.areas import set_areas, with_area
from app.services.osm import fetch_areas
from app.services.trail_lock import TrailsBusy, changing_trails

# Trails are looked up together if they fit in a box this wide and high, in degrees
BOX_DEGREES = 0.5


def boxes(session: Session) -> list[str]:
    """Bounding boxes that hold every trail whole, few enough to ask about each."""
    line = CanonicalRoute.geometry
    rows = session.exec(
        select(
            func.ST_YMin(line),
            func.ST_XMin(line),
            func.ST_YMax(line),
            func.ST_XMax(line),
        )
        .where(CanonicalRoute.id.in_(with_area()), CanonicalRoute.parent_id.is_(None))
        .order_by(CanonicalRoute.id)
    ).all()
    found = []
    for south, west, north, east in rows:
        for i, (s, w, n, e) in enumerate(found):
            s, w, n, e = min(s, south), min(w, west), max(n, north), max(e, east)
            if n - s <= BOX_DEGREES and e - w <= BOX_DEGREES:
                found[i] = (s, w, n, e)
                break
        else:
            found.append((south, west, north, east))
    # A little wider, so that rounding leaves no trail outside
    return [
        f"{s - 0.001:.5f},{w - 0.001:.5f},{n + 0.001:.5f},{e + 0.001:.5f}"
        for s, w, n, e in found
    ]


def add_areas(session: Session) -> bool:
    """Whether OpenStreetMap answered for every trail."""
    todo = boxes(session)
    session.commit()  # Holds nothing in the database during the slow part
    failed = 0
    for number, bbox in enumerate(todo, 1):
        areas = fetch_areas(bbox)
        if areas is None:
            failed += 1
            result = "no answer"
        else:
            found, none = set_areas(areas, bbox, session)
            session.commit()
            result = f"{found} trails and sections in a park or forest, {none} not"
        print(f"[{number}/{len(todo)}] {bbox}: {result}", flush=True)
    if failed:
        print(f"{failed} got no answer. Run this again later.")
    return failed == 0


def main() -> None:
    try:
        with changing_trails() as connection, Session(connection) as session:
            done = add_areas(session)
    except TrailsBusy as e:
        sys.exit(str(e))
    sys.exit(0 if done else 1)


if __name__ == "__main__":
    main()
