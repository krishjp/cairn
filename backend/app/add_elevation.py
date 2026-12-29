"""
Adds the climb to trails that have none, or whose line has changed. Each trail is saved
when it's done, so this can be stopped and run again.
"""

import sys

from sqlmodel import Session, select

from app.core.db import engine
from app.models.models import CanonicalRoute, TrailElevation
from app.services.elevation import (
    NoCoverage,
    ServiceDown,
    elevation_from,
    fetch_heights,
    line_key,
    sample_points,
)
from app.services.elevation_files import file_name, heights
from app.services.trail_line import TrailLine

# After this many trails in a row without an answer, the USGS is down
MAX_FAILURES = 3
FEET_PER_METER = 3.28084


def trails_to_do(session: Session) -> list[int]:
    """Sections aren't among them: theirs comes from their trail's."""
    rows = session.exec(
        select(CanonicalRoute.id, CanonicalRoute.geometry, TrailElevation.line_key)
        .outerjoin(TrailElevation, TrailElevation.route_id == CanonicalRoute.id)
        .where(CanonicalRoute.parent_id.is_(None))
        .order_by(CanonicalRoute.id)
    ).all()
    todo = []
    for id, geometry, key in rows:
        line = TrailLine.of(geometry)
        if key != line_key(line):
            todo.append((file_name(*line.point_at(0)) or "", id))
    # By elevation file, so that each is read once and few are held
    return [id for _, id in sorted(todo)]


def save(route_id: int, key: str, fields: dict, session: Session) -> bool:
    """False if the trail was changed or deleted while the USGS was answering."""
    trail = session.exec(
        select(CanonicalRoute)
        .where(CanonicalRoute.id == route_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).first()
    if not trail or line_key(TrailLine.of(trail.geometry)) != key:
        session.rollback()
        return False
    old = session.get(TrailElevation, route_id)
    if old:
        session.delete(old)
        session.flush()
    session.add(TrailElevation(route_id=route_id, **fields))
    session.commit()
    return True


def add_elevation(session: Session) -> bool:
    """Whether the USGS answered for every trail."""
    todo = trails_to_do(session)
    print(f"{len(todo)} trails to do")
    added = failed = in_a_row = 0
    for number, route_id in enumerate(todo, 1):
        trail = session.get(CanonicalRoute, route_id)
        if not trail:
            continue
        name, line = trail.name, TrailLine.of(trail.geometry)
        session.commit()  # Holds nothing in the database during the slow part
        try:
            found = heights(sample_points(line)) or fetch_heights(line)
            fields = elevation_from(line, found)
        except NoCoverage:
            in_a_row = 0
            result = "the USGS doesn't have all of it, so left out"
        except ServiceDown as e:
            failed += 1
            in_a_row += 1
            result = f"no answer ({e})"
        else:
            in_a_row = 0
            if save(route_id, fields["line_key"], fields, session):
                added += 1
                up, down = (
                    round(fields[k] * FEET_PER_METER) for k in ("up_m", "down_m")
                )
                result = f"{up} ft up, {down} ft down"
            else:
                result = "changed meanwhile, so left for next time"
        print(f"[{number}/{len(todo)}] {name}: {result}", flush=True)
        if in_a_row == MAX_FAILURES:
            print("The USGS isn't answering. Run this again later.")
            break
    print(f"Added {added}. {failed} got no answer.")
    return failed == 0


if __name__ == "__main__":
    with Session(engine) as session:
        sys.exit(0 if add_elevation(session) else 1)
