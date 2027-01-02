"""
Stand-in for the Strava API, used when STRAVA_MOCK is on.

Returns the same shapes as Strava, so login, sync and matching run their normal code.
Hikes follow trails already in the database, so seed some first for matches to work.
"""

import time
from datetime import datetime, timedelta, timezone

from sqlmodel import Session, select

from app.core.db import engine
from app.models.models import CanonicalRoute
from app.services.trail_line import TrailLine

ATHLETE = {"id": 1, "firstname": "Mock", "lastname": "Hiker"}

# Mock activity ids are this base plus the trail's id, far above real Strava ids.
# The base itself is a hike that is on no known trail.
ACTIVITY_ID_BASE = 9_000_000_000_000_000
# One more hike covers only part of the longest trail, if there is a long one
PARTIAL_ID_BASE = 9_001_000_000_000_000  # Still exact in JavaScript
PARTIAL_RANGE = (0.2, 0.35)
LONG_TRAIL_M = 10_000
OFF_TRAIL_LATLNG = [[0.0, 0.0], [0.01, 0.01], [0.02, 0.01]]
MAX_TRAILS = 8

NOTES = [
    "Clear views from the top.",
    "Steeper than it looked on the map.",
    None,
    "Crowded near the trailhead, quiet after that.",
]


def _token() -> dict:
    return {
        "access_token": "mock-access-token",
        "refresh_token": "mock-refresh-token",
        "expires_at": int(time.time()) + 6 * 60 * 60,
    }


def exchange_code_for_token(code: str) -> dict:
    return {**_token(), "athlete": ATHLETE}


def refresh_access_token(refresh_token: str) -> dict:
    return _token()


def _activity(activity_id: int, name: str, distance: float, index: int) -> dict:
    start = datetime.now(timezone.utc).replace(microsecond=0) - timedelta(
        days=3 + index * 9
    )
    return {
        "id": activity_id,
        "name": name,
        "type": "Hike",
        "sport_type": "Hike",
        "distance": round(distance, 1),
        "moving_time": int(distance / 1.1),  # About 4 km/h
        "start_date": start.isoformat().replace("+00:00", "Z"),
        "description": NOTES[index % len(NOTES)],
        "kudos_count": (index * 3) % 11,
        "comment_count": index % 3,
    }


def _trail_activity(route: CanonicalRoute, index: int) -> dict:
    return _activity(
        ACTIVITY_ID_BASE + route.id,
        f"Hike on {route.name}",
        TrailLine.of(route.geometry).length,
        index,
    )


def _partial_line(route: CanonicalRoute) -> TrailLine:
    line = TrailLine.of(route.geometry)
    start, end = (share * line.length for share in PARTIAL_RANGE)
    return TrailLine(line.slice(start, end).coords)


def _partial_activity(route: CanonicalRoute, index: int) -> dict:
    return _activity(
        PARTIAL_ID_BASE + route.id,
        f"Part of {route.name}",
        _partial_line(route).length,
        index,
    )


def _find_route(
    activity_id: int, session: Session
) -> tuple[CanonicalRoute | None, bool]:
    """The trail a mock activity is on, and whether it covers only part of it."""
    is_partial = activity_id >= PARTIAL_ID_BASE
    base = PARTIAL_ID_BASE if is_partial else ACTIVITY_ID_BASE
    return session.get(CanonicalRoute, activity_id - base), is_partial


def get_recent_activities(access_token: str, limit: int = 10) -> list[dict]:
    with Session(engine) as session:
        routes = session.exec(
            select(CanonicalRoute)
            .where(CanonicalRoute.parent_id.is_(None))
            .order_by(CanonicalRoute.id)
            .limit(MAX_TRAILS)
        ).all()
        activities = [_trail_activity(route, i) for i, route in enumerate(routes)]
        longest = session.exec(
            select(CanonicalRoute)
            .where(CanonicalRoute.parent_id.is_(None))
            .where(CanonicalRoute.length_m >= LONG_TRAIL_M)
            .order_by(CanonicalRoute.length_m.desc(), CanonicalRoute.id)
            .limit(1)
        ).first()
        if longest:
            activities.append(_partial_activity(longest, len(activities)))
    activities.append(
        _activity(ACTIVITY_ID_BASE, "Hike off the map", 3200, len(activities))
    )
    return activities[:limit]


def get_activity(activity_id: int, access_token: str) -> dict:
    with Session(engine) as session:
        route, is_partial = _find_route(activity_id, session)
        if route:
            return (_partial_activity if is_partial else _trail_activity)(route, 0)
    return _activity(activity_id, "Hike off the map", 3200, 0)


def get_activity_stream(activity_id: int, access_token: str) -> dict:
    latlng = OFF_TRAIL_LATLNG
    with Session(engine) as session:
        route, is_partial = _find_route(activity_id, session)
        if route:
            line = _partial_line(route) if is_partial else TrailLine.of(route.geometry)
            latlng = line.points[:, ::-1].tolist()
    return {"latlng": {"data": latlng}}
