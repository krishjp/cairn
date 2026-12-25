import time
import uuid
from unittest.mock import MagicMock, patch
from urllib.parse import parse_qs, urlsplit

import pytest
import requests
from fastapi.testclient import TestClient
from sqlmodel import Session, select

from app.core.config import settings
from app.models.models import (
    Activity,
    CanonicalRoute,
    Follow,
    StravaAccount,
    User,
    UserRouteRating,
)

LINE = "LINESTRING(0 0, 1 1)"
EXCHANGE = "app.api.v1.endpoints.strava.strava_service.exchange_code_for_token"
RECENT = "app.api.v1.endpoints.strava.strava_service.get_recent_activities"
TOKEN_POST = "app.services.strava.requests.post"
STREAM = "app.api.v1.endpoints.strava.get_activity_stream"


def add_user(session: Session, name: str, **kwargs) -> User:
    # The `client` fixture authenticates as the first user added.
    user = User(display_name=name, username=name, **kwargs)
    session.add(user)
    session.flush()
    return user


# --- PATCH /users/me ---


def test_patch_me_ignores_protected_fields(client: TestClient, session: Session):
    me = add_user(session, "me")
    my_id = str(me.id)

    res = client.patch(
        "/api/v1/users/me",
        json={
            "is_private": True,
            "display_name": "New Name",
            "is_admin": True,
            "id": str(uuid.uuid4()),
            "username": "hijacked",
        },
    )

    assert res.status_code == 200
    body = res.json()
    assert body["is_private"] is True
    assert body["display_name"] == "New Name"
    assert body["is_admin"] is False
    assert body["id"] == my_id
    assert body["username"] == "me"


def test_patch_me_null_does_not_clear_is_private(client: TestClient, session: Session):
    add_user(session, "me", is_private=True)

    res = client.patch("/api/v1/users/me", json={"is_private": None})

    assert res.status_code == 200
    assert res.json()["is_private"] is True
    assert res.json()["display_name"] == "me"


# --- OAuth redirect targets ---


@pytest.mark.parametrize(
    "target",
    [
        "cairn-app://",
        "cairn-app://auth/strava",
        "http://localhost:8081",
        "http://localhost:19006/auth/strava?x=1&y=2",
        "exp://192.168.1.20:8081/--/auth",
    ],
)
def test_authorize_accepts_allowed_targets(client: TestClient, target: str):
    res = client.get("/api/v1/strava/authorize", params={"redirect_uri": target})

    assert res.status_code == 200
    query = parse_qs(urlsplit(res.json()["url"]).query)
    assert query["state"] == [target]
    assert len(query["redirect_uri"]) == 1


BAD_TARGETS = [
    "https://evil.com",
    "http://localhost:8081@evil.com",
    "http://evil.com@localhost:8081",
    "http://localhost:8081\\@evil.com",
    "http://localhost:8081.evil.com",
    "http://localhost.evil.com:8081",
    "http://localhost:80811",
    "http://localhost",
    "https://localhost:8081",
    "//localhost:8081",
    "javascript:alert(1)",
    "cairn-app-evil://auth",
    "http://localhost:8081/\\x",
    "http://localhost:8081/#x",
    "http://localhost:8081/ x",
    "",
]


@pytest.mark.parametrize("target", BAD_TARGETS)
def test_authorize_and_callback_reject_other_targets(client: TestClient, target: str):
    res = client.get("/api/v1/strava/authorize", params={"redirect_uri": target})
    assert res.status_code == 400

    with patch(EXCHANGE) as exchange:
        res = client.get(
            "/api/v1/strava/callback",
            params={"code": "abc", "state": target},
            follow_redirects=False,
        )
    assert res.status_code == 400
    exchange.assert_not_called()


def test_callback_redirects_to_allowed_target(client: TestClient):
    token_data = {
        "athlete": {"id": 4242, "firstname": "Ada", "lastname": "Hiker"},
        "access_token": "a",
        "refresh_token": "r",
        "expires_at": int(time.time()) + 3600,
    }
    with patch(EXCHANGE, return_value=token_data):
        res = client.get(
            "/api/v1/strava/callback",
            params={"code": "abc", "state": "cairn-app://auth/strava"},
            follow_redirects=False,
        )

    assert res.status_code == 307
    assert res.headers["location"].startswith(
        "cairn-app://auth/strava?status=success&token="
    )


# --- Strava token refresh ---


def add_strava_account(session: Session, expires_at) -> StravaAccount:
    me = add_user(session, "me")
    account = StravaAccount(
        strava_id=777,
        user_id=me.id,
        access_token="old-access",
        refresh_token="old-refresh",
        expires_at=expires_at,
    )
    session.add(account)
    session.commit()
    return account


@pytest.mark.parametrize("expires_in", [None, -10, 60])
def test_sync_refreshes_stale_token(client: TestClient, session: Session, expires_in):
    expires_at = None if expires_in is None else int(time.time()) + expires_in
    account = add_strava_account(session, expires_at)
    new_expiry = int(time.time()) + 21600
    response = MagicMock()
    response.json.return_value = {
        "access_token": "new-access",
        "refresh_token": "new-refresh",
        "expires_at": new_expiry,
    }

    with patch(TOKEN_POST, return_value=response) as post, patch(
        RECENT, return_value=[]
    ) as recent:
        res = client.post("/api/v1/strava/sync")

    assert res.status_code == 200
    assert post.call_args.kwargs["data"]["grant_type"] == "refresh_token"
    assert post.call_args.kwargs["data"]["refresh_token"] == "old-refresh"
    recent.assert_called_once_with("new-access")
    session.refresh(account)
    assert account.access_token == "new-access"
    assert account.refresh_token == "new-refresh"
    assert account.expires_at == new_expiry


def test_sync_keeps_fresh_token(client: TestClient, session: Session):
    add_strava_account(session, int(time.time()) + 3600)

    with patch(TOKEN_POST) as post, patch(RECENT, return_value=[]) as recent:
        res = client.post("/api/v1/strava/sync")

    assert res.status_code == 200
    post.assert_not_called()
    recent.assert_called_once_with("old-access")


def test_sync_asks_to_reconnect_when_refresh_fails(
    client: TestClient, session: Session
):
    add_strava_account(session, int(time.time()) - 10)

    with patch(TOKEN_POST, side_effect=requests.HTTPError("400")), patch(
        RECENT
    ) as recent:
        res = client.post("/api/v1/strava/sync")

    assert res.status_code == 400
    assert "reconnect Strava" in res.json()["detail"]
    recent.assert_not_called()


def no_stream():
    response = requests.Response()
    response.status_code = 404  # What Strava says of a hike typed in by hand
    return requests.HTTPError("Not Found", response=response)


@pytest.mark.parametrize(
    "odd",
    [{"latlng": {"data": [[1.0, 1.0]]}}, no_stream()],
    ids=["a track of one point", "no track at all"],
)
def test_sync_goes_on_past_a_hike_without_a_line(
    client: TestClient, session: Session, odd
):
    add_strava_account(session, int(time.time()) + 3600)
    good = {"latlng": {"data": [[1.0, 1.0], [1.01, 1.0]]}}
    hikes = [{"id": i, "type": "Hike", "name": f"Hike {i}"} for i in (1, 2)]

    def stream(activity_id, token):
        if activity_id == 2:
            return good
        if isinstance(odd, Exception):
            raise odd
        return odd

    with patch(RECENT, return_value=hikes), patch(STREAM, side_effect=stream):
        res = client.post("/api/v1/strava/sync")

    assert (res.status_code, res.json().get("synced")) == (200, 1)
    assert session.exec(select(Activity.name)).all() == ["Hike 2"]


# --- Other users' activities ---


def add_activities(session: Session, user: User) -> None:
    route = CanonicalRoute(name="Ridge", geometry=LINE)
    session.add(route)
    session.flush()
    for name, route_id in (("matched", route.id), ("unmatched", None)):
        session.add(
            Activity(
                user_id=user.id,
                name=name,
                raw_polyline=LINE,
                canonical_route_id=route_id,
                notes="private note",
            )
        )
    session.commit()


def get_activities(client: TestClient, user: User):
    return client.get(
        "/api/v1/strava/activities",
        params={"user_id": str(user.id), "only_matched": False},
    )


@pytest.mark.parametrize(
    "is_private,follow_status,allowed",
    [
        (False, None, True),
        (True, None, False),
        (True, "pending", False),
        (True, "accepted", True),
    ],
)
def test_other_users_activities(
    client: TestClient, session: Session, is_private, follow_status, allowed
):
    me = add_user(session, "me")
    other = add_user(session, "other", is_private=is_private)
    if follow_status:
        session.add(
            Follow(follower_id=me.id, followed_id=other.id, status=follow_status)
        )
    add_activities(session, other)
    matched = session.exec(
        select(Activity).where(Activity.canonical_route_id.is_not(None))
    ).one()
    rating = UserRouteRating(
        user_id=other.id, canonical_route_id=matched.canonical_route_id
    )
    session.add(rating)
    session.commit()

    res = get_activities(client, other)

    if not allowed:
        assert res.status_code == 403
        return
    assert res.status_code == 200
    assert [a["id"] for a in res.json()] == [str(matched.id)]
    assert not {"name", "notes"} & res.json()[0].keys()

    # Hikes for friends only, and those not ranked yet, are left out
    if not is_private:
        rating.is_private = True
        session.commit()
        assert get_activities(client, other).json() == []
    session.delete(rating)
    session.commit()
    assert get_activities(client, other).json() == []


def test_own_activities_keep_notes(client: TestClient, session: Session):
    me = add_user(session, "me", is_private=True)
    add_activities(session, me)

    res = get_activities(client, me)

    assert res.status_code == 200
    assert len(res.json()) == 2
    assert all(a["notes"] == "private note" for a in res.json())


# --- Follow requests ---


def test_follow_requests_include_username(client: TestClient, session: Session):
    me = add_user(session, "me")
    fan = add_user(session, "fan")
    session.add(Follow(follower_id=fan.id, followed_id=me.id, status="pending"))
    session.commit()

    res = client.get("/api/v1/users/requests")

    assert res.status_code == 200
    assert res.json()[0]["username"] == "fan"


def test_webhook_refreshes_expired_token(client: TestClient, session: Session):
    account = add_strava_account(session, int(time.time()) - 10)
    response = MagicMock()
    response.json.return_value = {
        "access_token": "new-access",
        "refresh_token": "new-refresh",
        "expires_at": int(time.time()) + 21600,
    }
    base = "app.api.v1.endpoints.strava."

    with patch(TOKEN_POST, return_value=response), patch(
        base + "strava_service.get_activity", return_value={"type": "Run"}
    ) as get_act, patch(base + "get_activity_stream", return_value={}) as get_stream:
        res = client.post(
            "/api/v1/strava/webhook",
            json={
                "object_type": "activity",
                "aspect_type": "create",
                "object_id": 5,
                "owner_id": 777,
            },
        )

    assert res.status_code == 200
    get_act.assert_called_once_with(5, "new-access")
    get_stream.assert_called_once_with(5, "new-access")
    session.refresh(account)
    assert account.refresh_token == "new-refresh"


@pytest.mark.parametrize(
    "environment,status", [("development", 200), ("production", 404)]
)
def test_admins_can_sign_in_as_others_only_in_development(
    client, session, monkeypatch, environment, status
):
    add_user(session, "me", is_admin=True)
    other = add_user(session, "other")
    monkeypatch.setattr(settings, "ENVIRONMENT", environment)

    res = client.post("/api/v1/auth/mock-login", params={"display_name": "other"})

    assert res.status_code == status
    assert (res.json().get("user") or {}).get("id") == (
        str(other.id) if status == 200 else None
    )
