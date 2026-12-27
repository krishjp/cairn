from datetime import datetime
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import pytest

from app.core.config import settings
from app.models.models import Activity, CanonicalRoute, User
from app.services import strava, strava_mock
from app.services.matching import match_activity_to_route

APP_URL = "http://localhost:8081"


@pytest.fixture
def mock_mode(monkeypatch):
    monkeypatch.setattr(settings, "STRAVA_MOCK", True)
    with patch("requests.get") as get, patch("requests.post") as post:
        yield
    get.assert_not_called()
    post.assert_not_called()


def test_mock_is_off_by_default():
    assert type(settings).model_fields["STRAVA_MOCK"].default is False


def test_login_works_without_strava(client, mock_mode):
    url = client.get(
        "/api/v1/strava/authorize", params={"redirect_uri": APP_URL}
    ).json()["url"]
    assert url.startswith(settings.STRAVA_REDIRECT_URI)

    callback = urlsplit(url)
    response = client.get(
        f"{callback.path}?{callback.query}", follow_redirects=False
    )
    target = response.headers["location"]
    assert target.startswith(APP_URL)
    assert parse_qs(urlsplit(target).query)["status"] == ["success"]


def test_mock_mode_still_checks_the_redirect(client, mock_mode):
    response = client.get(
        "/api/v1/strava/authorize", params={"redirect_uri": "https://evil.example"}
    )
    assert response.status_code == 400


def test_unmatched_activity_has_a_track(mock_mode):
    activity = strava.get_recent_activities("t", limit=50)[-1]
    assert activity["id"] == strava_mock.ACTIVITY_ID_BASE
    stream = strava.get_activity_stream(activity["id"], "t")
    assert len(strava.read_stream(stream).line.coords) == 3


def test_new_activity_with_wkt_track_is_matched(session):
    """Sync matches an activity before it is reloaded, while its track is still WKT."""
    track = "LINESTRING(-122.1 45.1, -122.2 45.2)"
    user = User(display_name="Hiker", username="wkt_hiker")
    route = CanonicalRoute(name="WKT Trail", geometry=track)
    session.add_all([user, route])
    session.flush()
    activity = Activity(
        user_id=user.id,
        strava_activity_id=424242,
        raw_polyline=track,
        name="Hike",
        sport_type="Hike",
        distance=5000,
        moving_time=3600,
        start_date=datetime(2026, 1, 1),
    )
    session.add(activity)
    session.flush()

    match = match_activity_to_route(activity.id, session=session)
    assert match is not None and match[0] == route.id


def test_no_strava_without_keys(client, monkeypatch):
    monkeypatch.setattr(settings, "STRAVA_MOCK", False)
    monkeypatch.setattr(settings, "STRAVA_CLIENT_ID", None)

    response = client.get("/api/v1/strava/authorize", params={"redirect_uri": APP_URL})

    assert response.status_code == 503
