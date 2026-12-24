"""
Stand-in for the Strava API, used when STRAVA_MOCK is on.

Returns the same shapes as Strava, so login, sync and matching run their normal code.
Hikes follow trails already in the database, so seed some first for matches to work.
"""

import time
from datetime import datetime, timedelta, timezone

from geoalchemy2.shape import to_shape
from sqlmodel import Session, select

from app.core.db import engine
from app.models.models import CanonicalRoute

ATHLETE = {"id": 1, "firstname": "Mock", "lastname": "Hiker"}

# Mock activity ids are this base plus the trail's id, far above real Strava ids.
# The base itself is a hike that is on no known trail.
ACTIVITY_ID_BASE = 9_000_000_000_000_000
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
    distance = to_shape(route.geometry).length * 111_320  # Degrees to metres, roughly
    return _activity(
        ACTIVITY_ID_BASE + route.id, f"Hike on {route.name}", distance, index
    )


def get_recent_activities(access_token: str, limit: int = 10) -> list[dict]:
    with Session(engine) as session:
        routes = session.exec(
            select(CanonicalRoute).order_by(CanonicalRoute.id).limit(MAX_TRAILS)
        ).all()
        activities = [_trail_activity(route, i) for i, route in enumerate(routes)]
    activities.append(
        _activity(ACTIVITY_ID_BASE, "Hike off the map", 3200, len(activities))
    )
    return activities[:limit]


def get_activity(activity_id: int, access_token: str) -> dict:
    with Session(engine) as session:
        route = session.get(CanonicalRoute, activity_id - ACTIVITY_ID_BASE)
        if route:
            return _trail_activity(route, 0)
    return _activity(activity_id, "Hike off the map", 3200, 0)


def get_activity_stream(activity_id: int, access_token: str) -> dict:
    latlng = OFF_TRAIL_LATLNG
    with Session(engine) as session:
        route = session.get(CanonicalRoute, activity_id - ACTIVITY_ID_BASE)
        if route:
            latlng = [[lat, lon] for lon, lat in to_shape(route.geometry).coords]
    return {"latlng": {"data": latlng}}
