"""The same hike arriving twice: Strava events and GPX uploads."""

import asyncio
import time
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import MagicMock, patch

import pytest
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, delete, select

from app.api.v1.endpoints import activities as uploads
from app.api.v1.endpoints import strava as strava_endpoints
from app.core.config import settings
from app.core.db import engine
from app.models.models import Activity, SectionSuggestion, StravaAccount, User
from app.services import strava
from app.services.account_data import delete_account

API = "/api/v1"
SERVICE = "app.api.v1.endpoints.strava.strava_service"
WKT = "LINESTRING(5 5, 5 5.01)"
EVENT = {
    "object_type": "activity",
    "aspect_type": "create",
    "object_id": 555,
    "owner_id": 4242,
}


@pytest.fixture
def linked(session: Session):
    user = User(display_name="Linked", username="dup_linked")
    session.add(user)
    session.flush()
    session.add(
        StravaAccount(
            strava_id=4242,
            user_id=user.id,
            access_token="t",
            expires_at=int(time.time()) + 3600,
        )
    )
    session.commit()
    return user


def saved(session):
    return session.exec(select(Activity)).all()


def test_one_row_per_strava_hike(session, linked):
    for _ in range(2):
        session.add(Activity(user_id=linked.id, strava_activity_id=1, raw_polyline=WKT))

    with pytest.raises(IntegrityError):
        session.flush()


def test_insert_on_conflict(session, linked):
    data = {"name": "Once", "start_date": "2026-01-01T10:00:00Z"}
    track = strava.read_stream({"latlng": {"data": [[5, 5], [5.01, 5]]}})

    assert strava.add_activity(session, linked.id, data, 1, track)
    assert strava.add_activity(session, linked.id, data, 1, track) is None
    assert len(saved(session)) == 1


def test_webhook_twice(client, session, linked):
    with patch(f"{SERVICE}.get_activity", return_value={"type": "Run"}) as fetch:
        with patch(
            "app.api.v1.endpoints.strava.get_activity_stream",
            return_value={"latlng": {"data": [[5, 5], [5.01, 5]]}},
        ):
            for _ in range(2):
                assert (
                    client.post(f"{API}/strava/webhook", json=EVENT).status_code == 200
                )

    assert len(saved(session)) == 1
    assert fetch.call_count == 1


@pytest.mark.parametrize(
    "body",
    [b"not json", b"[]", b"{}", b'{"object_type": "activity", "object_id": "x"}'],
)
def test_webhook_validates_its_body(client, body):
    res = client.post(
        f"{API}/strava/webhook",
        content=body,
        headers={"content-type": "application/json"},
    )

    assert res.status_code == 422


def test_webhook_subscription(client, linked, monkeypatch):
    other = {**EVENT, "aspect_type": "update"}
    # Not configured: anything goes
    assert client.post(f"{API}/strava/webhook", json=other).status_code == 200

    monkeypatch.setattr(settings, "STRAVA_WEBHOOK_SUBSCRIPTION_ID", 9)

    assert client.post(f"{API}/strava/webhook", json=other).status_code == 403
    mine = {**other, "subscription_id": 9}
    assert client.post(f"{API}/strava/webhook", json=mine).status_code == 200


def test_every_strava_call_has_a_timeout(monkeypatch):
    monkeypatch.setattr(settings, "STRAVA_MOCK", False)
    fake = MagicMock()
    monkeypatch.setattr(strava.requests, "get", fake)
    monkeypatch.setattr(strava.requests, "post", fake)

    strava.exchange_code_for_token("c")
    strava.refresh_access_token("r")
    strava.get_activity_stream(1, "a")
    strava.get_activity(1, "a")
    strava.get_recent_activities("a")

    assert fake.call_count == 5
    assert all(call.kwargs.get("timeout") for call in fake.call_args_list)


def test_handlers_do_not_block_the_event_loop():
    for route in strava_endpoints.router.routes:
        assert not asyncio.iscoroutinefunction(route.endpoint), route.path


def gpx_without_times(lat=5.01) -> bytes:
    return (
        '<gpx version="1.1"><trk><trkseg><trkpt lat="5" lon="5"/>'
        f'<trkpt lat="{lat}" lon="5"/></trkseg></trk></gpx>'
    ).encode()


def test_gpx_without_times_twice(client, session, linked):
    def upload(data):
        return client.post(
            f"{API}/activities/gpx", files={"file": ("a.gpx", data)}
        ).json()

    first = upload(gpx_without_times())
    again = upload(gpx_without_times())
    longer = upload(gpx_without_times(5.02))

    assert again["already_logged"] is True
    assert again["activity"]["id"] == first["activity"]["id"]
    assert longer["already_logged"] is False
    assert len(saved(session)) == 2


def test_gpx_sent_twice_at_once(monkeypatch):
    """Needs real transactions, so it cleans up after itself."""
    with Session(engine) as session:
        user = User(display_name="Twice", username="dup_twice")
        session.add(user)
        session.commit()
        user_id = user.id
    find = uploads._find_recording

    def slow_find(*args):
        found = find(*args)
        time.sleep(0.5)  # Long enough for the other request to look too
        return found

    monkeypatch.setattr(uploads, "_find_recording", slow_find)

    def upload(_):
        with Session(engine) as session:
            user = session.get(User, user_id)
            return uploads.upload_gpx(
                uploads.GpxUpload(gpx_without_times()), user, session
            )

    try:
        with ThreadPoolExecutor(2) as pool:
            results = list(pool.map(upload, range(2)))
        assert sorted(r["already_logged"] for r in results) == [False, True]
    finally:
        with Session(engine) as session:
            mine = select(Activity.id).where(Activity.user_id == user_id)
            session.exec(
                delete(SectionSuggestion).where(SectionSuggestion.activity_id.in_(mine))
            )
            delete_account(session.get(User, user_id), session)
