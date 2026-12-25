import time
import uuid
import requests
import polyline
from datetime import datetime
from typing import Optional
from shapely.geometry import LineString
from sqlalchemy.dialects.postgresql import insert
from sqlmodel import Session
from app.core.config import settings
from app.models.models import Activity, StravaAccount
from app.services import strava_mock

# Refresh this long before Strava's stated expiry.
TOKEN_EXPIRY_MARGIN_SECONDS = 5 * 60
TIMEOUT_SECONDS = 10


class StravaTokenError(Exception):
    """No usable access token; the user needs to reconnect Strava."""


def exchange_code_for_token(code: str):
    """Exchange OAuth2 code for access and refresh tokens."""
    if settings.STRAVA_MOCK:
        return strava_mock.exchange_code_for_token(code)
    url = "https://www.strava.com/oauth/token"
    payload = {
        "client_id": settings.STRAVA_CLIENT_ID,
        "client_secret": settings.STRAVA_CLIENT_SECRET,
        "code": code,
        "grant_type": "authorization_code",
    }
    response = requests.post(url, data=payload, timeout=TIMEOUT_SECONDS)
    response.raise_for_status()
    return response.json()


def refresh_access_token(refresh_token: str):
    """Trade a refresh token for a new access token."""
    if settings.STRAVA_MOCK:
        return strava_mock.refresh_access_token(refresh_token)
    url = "https://www.strava.com/oauth/token"
    payload = {
        "client_id": settings.STRAVA_CLIENT_ID,
        "client_secret": settings.STRAVA_CLIENT_SECRET,
        "refresh_token": refresh_token,
        "grant_type": "refresh_token",
    }
    response = requests.post(url, data=payload, timeout=TIMEOUT_SECONDS)
    response.raise_for_status()
    return response.json()


def get_valid_access_token(account: StravaAccount, session: Session) -> str:
    """Return a usable access token for the account, refreshing it if needed."""
    expires_at = account.expires_at
    if expires_at and expires_at - time.time() > TOKEN_EXPIRY_MARGIN_SECONDS:
        return account.access_token

    if not account.refresh_token:
        # Nothing to refresh with. A token of unknown age may still work.
        if expires_at is None and account.access_token:
            return account.access_token
        raise StravaTokenError("No refresh token")

    try:
        data = refresh_access_token(account.refresh_token)
        access_token = data["access_token"]
        refresh_token = data["refresh_token"]
        new_expires_at = data["expires_at"]
    except (requests.RequestException, ValueError, KeyError) as e:
        raise StravaTokenError("Token refresh failed") from e

    account.access_token = access_token
    account.refresh_token = refresh_token
    account.expires_at = new_expires_at
    session.add(account)
    # Commit now: Strava rotates refresh tokens, so a later rollback must not lose it.
    session.commit()
    return access_token


def decode_polyline_to_wkt(encoded_polyline: str) -> str:
    """Convert Strava polyline to WKT LineString."""
    coords = polyline.decode(encoded_polyline)
    # Strava returns (lat, lon), Shapely expects (lon, lat) for GeoJSON/PostGIS
    line = LineString([(c[1], c[0]) for c in coords])
    return line.wkt


def get_activity_stream(activity_id: int, access_token: str):
    """Fetch activity stream (lat/lng) from Strava."""
    if settings.STRAVA_MOCK:
        return strava_mock.get_activity_stream(activity_id, access_token)
    url = f"https://www.strava.com/api/v3/activities/{activity_id}/streams"
    headers = {"Authorization": f"Bearer {access_token}"}
    params = {"keys": "latlng", "key_by_type": "true"}
    response = requests.get(
        url, headers=headers, params=params, timeout=TIMEOUT_SECONDS
    )
    response.raise_for_status()
    return response.json()


def get_activity(activity_id: int, access_token: str):
    """Fetch activity details from Strava."""
    if settings.STRAVA_MOCK:
        return strava_mock.get_activity(activity_id, access_token)
    url = f"https://www.strava.com/api/v3/activities/{activity_id}"
    headers = {"Authorization": f"Bearer {access_token}"}
    response = requests.get(url, headers=headers, timeout=TIMEOUT_SECONDS)
    response.raise_for_status()
    return response.json()


def get_recent_activities(access_token: str, limit: int = 10):
    """Fetch recent activities from Strava."""
    if settings.STRAVA_MOCK:
        return strava_mock.get_recent_activities(access_token, limit)
    url = "https://www.strava.com/api/v3/athlete/activities"
    headers = {"Authorization": f"Bearer {access_token}"}
    params = {"per_page": limit}
    response = requests.get(
        url, headers=headers, params=params, timeout=TIMEOUT_SECONDS
    )
    response.raise_for_status()
    return response.json()


def stream_to_wkt(stream_data: dict) -> Optional[str]:
    """Convert Strava stream data to WKT LineString."""
    latlng = stream_data.get("latlng", {}).get("data")
    if not latlng or len(latlng) < 2:  # One point is no line
        return None
    # Strava returns [lat, lon], Shapely expects (lon, lat)
    line = LineString([(pt[1], pt[0]) for pt in latlng])
    return line.wkt


def add_activity(
    session: Session, user_id: uuid.UUID, data: dict, activity_id: int, wkt: str
) -> Optional[uuid.UUID]:
    """
    Save a Strava hike and return its id, or None if this person already has it: a
    sync and a webhook can arrive for the same hike at once.
    """
    start_date = None
    if data.get("start_date"):
        try:
            start_date = datetime.fromisoformat(
                data["start_date"].replace("Z", "+00:00")
            )
        except ValueError:
            pass
    activity = Activity(
        user_id=user_id,
        strava_activity_id=activity_id,
        raw_polyline=wkt,
        name=data.get("name"),
        sport_type=data.get("sport_type") or data.get("type"),
        distance=data.get("distance"),
        moving_time=data.get("moving_time"),
        start_date=start_date,
        notes=data.get("description"),
        reactions_count=data.get("kudos_count", 0),
        comments_count=data.get("comment_count", 0),
    )
    return session.exec(
        insert(Activity)
        .values(**activity.model_dump())
        .on_conflict_do_nothing(index_elements=["user_id", "strava_activity_id"])
        .returning(Activity.id)
    ).scalar_one_or_none()
