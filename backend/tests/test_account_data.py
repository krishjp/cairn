"""Deleting an account, exporting it and signing out everywhere."""

import base64
import uuid
from datetime import datetime, timedelta

import pytest
from sqlmodel import Session, select, text

from app.api.deps import get_current_user, get_optional_user
from app.core.security import create_access_token
from app.main import app
from app.models.models import (
    Activity,
    AuthIdentity,
    Bookmark,
    CanonicalRoute,
    Comparison,
    DataExport,
    EmailLogin,
    Follow,
    HikeReview,
    ReviewPhoto,
    SectionSuggestion,
    StravaAccount,
    User,
    UserAvatar,
    UserRouteRating,
)
from app.services.account_data import OWNED
from tests.conftest import add_hike

API = "/api/v1"


def everything(session: Session, name: str, route, section) -> User:
    """Someone with a row in every table that can hold their data."""
    user = User(display_name=name, username=f"data_{name}")
    session.add(user)
    session.flush()
    session.add(
        AuthIdentity(user_id=user.id, provider="email", subject=f"{name}@example.com")
    )
    session.add(
        EmailLogin(
            email=f"{name}@example.com",
            token_hash=uuid.uuid4().hex,
            code_hash="x",
            expires_at=datetime(2030, 1, 1),
        )
    )
    session.add(
        StravaAccount(
            strava_id=len(name) * 1000 + ord(name[0]),
            user_id=user.id,
            access_token=f"secret-{name}",
        )
    )
    for trail in (route, section):
        session.add(
            UserRouteRating(
                user_id=user.id, canonical_route_id=trail.id, public_comment=name
            )
        )
        add_hike(session, user.id, trail.id, notes=f"notes of {name}")
    loose = Activity(
        user_id=user.id, source="gpx", raw_polyline="LINESTRING(1 1, 1 1.01)"
    )
    session.add(loose)
    session.flush()
    session.add(SectionSuggestion(activity_id=loose.id))
    session.add(Bookmark(user_id=user.id, canonical_route_id=route.id))
    session.add(
        Comparison(user_id=user.id, winner_route_id=route.id, loser_route_id=section.id)
    )
    session.flush()
    return user


@pytest.fixture
def people(session: Session):
    route = CanonicalRoute(name="Kept Trail", geometry="LINESTRING(0 0, 0 0.05)")
    session.add(route)
    session.flush()
    section = CanonicalRoute(
        name="Kept Section",
        geometry="LINESTRING(0 0, 0 0.01)",
        parent_id=route.id,
        start_m=0,
        end_m=1000,
    )
    session.add(section)
    session.flush()
    me = everything(session, "leaving", route, section)
    friend = everything(session, "staying", route, section)
    session.add(Follow(follower_id=me.id, followed_id=friend.id))
    session.add(Follow(follower_id=friend.id, followed_id=me.id, status="pending"))
    session.commit()
    app.dependency_overrides[get_current_user] = lambda: me
    return me, friend, route, section


def rows_of(session: Session, user_id) -> int:
    return sum(
        len(session.exec(select(column).where(column == user_id)).all())
        for column in OWNED
    )


def test_every_reference_to_users_is_covered(session: Session):
    in_database = session.exec(
        text(
            """
            SELECT conrelid::regclass::text, a.attname
            FROM pg_constraint c
            JOIN pg_attribute a ON a.attrelid = c.conrelid AND a.attnum = ANY (c.conkey)
            WHERE c.contype = 'f' AND c.confrelid = 'users'::regclass
            """
        )
    ).all()

    assert {tuple(row) for row in in_database} == {
        (column.class_.__tablename__, column.key) for column in OWNED
    }


@pytest.mark.parametrize(
    "body", [b"", b"{", b"[]", b'{"confirm": "delete"}', b'{"confirm": true}']
)
def test_delete_needs_confirmation(client, session, people, body):
    res = client.request("DELETE", f"{API}/users/me", content=body)

    assert res.status_code == 400
    assert session.get(User, people[0].id)


def test_delete_account(client, session: Session, people):
    me, friend, route, section = people
    my_id, friend_id = me.id, friend.id
    before = rows_of(session, friend_id)

    res = client.request("DELETE", f"{API}/users/me", json={"confirm": "DELETE"})

    assert res.status_code == 204
    session.expire_all()
    assert session.get(User, my_id) is None
    assert rows_of(session, my_id) == 0
    assert len(session.exec(select(SectionSuggestion)).all()) == 1
    # Only the two follows between them went from the friend's data
    assert rows_of(session, friend_id) == before - 2
    assert session.get(CanonicalRoute, route.id) and session.get(
        CanonicalRoute, section.id
    )
    emails = session.exec(select(EmailLogin.email)).all()
    assert "leaving@example.com" not in emails and "staying@example.com" in emails


def test_export(client, session, people):
    client.post(f"{API}/users/me/export")
    res = client.get(f"{API}/users/me/export")

    assert res.status_code == 200
    assert "attachment" in res.headers["content-disposition"]
    data = res.json()
    assert data["profile"]["email"] == "leaving@example.com"
    assert len(data["hikes"]) == 3
    tracks = [h["track"] for h in data["hikes"] if h["track"]]
    assert tracks == [{"type": "LineString", "coordinates": [[1, 1], [1, 1.01]]}]
    assert {r["public_comment"] for r in data["ratings"]} == {"leaving"}
    assert data["comparisons"][0]["winner"]["trail_name"] == "Kept Trail"
    assert data["comparisons"][0]["loser"]["trail_name"] == "Kept Section"
    assert {(f["direction"], f["status"]) for f in data["follows"]} == {
        ("following", "accepted"),
        ("follower", "pending"),
    }
    assert {f["username"] for f in data["follows"]} == {"data_staying"}
    assert data["bookmarks"][0]["trail_name"] == "Kept Trail"
    assert "secret-" not in res.text and "staying@" not in res.text
    assert "notes of staying" not in res.text


def test_export_holds_the_pictures_themselves(client, session, people):
    me = people[0]
    hike = session.exec(select(Activity.id).where(Activity.user_id == me.id)).first()
    session.add(HikeReview(activity_id=hike, score=7))
    session.flush()
    session.add(ReviewPhoto(activity_id=hike, data=b"a photo"))
    session.merge(UserAvatar(user_id=me.id, data=b"a face"))
    session.commit()

    client.post(f"{API}/users/me/export")
    data = client.get(f"{API}/users/me/export").json()

    def held(picture):
        return base64.b64decode(picture.split(",", 1)[1])

    photos = [p for h in data["hikes"] for p in h["photos"]]
    assert b"a photo" in [held(p["image"]) for p in photos]
    assert held(data["profile"]["avatar"]) == b"a face"
    assert "signature=" not in str(data)


def bearer(user: User, version: int = 0) -> dict:
    token = create_access_token(user.id, version=version)
    return {"Authorization": f"Bearer {token}"}


def test_sign_out_everywhere(client, session, people):
    me, friend, *_ = people
    app.dependency_overrides.pop(get_current_user)
    app.dependency_overrides.pop(get_optional_user)
    old = bearer(me)

    assert (
        client.post(f"{API}/auth/sign-out-everywhere", headers=old).status_code == 204
    )

    assert client.get(f"{API}/users/me", headers=old).status_code == 401
    assert client.get(f"{API}/users/me", headers=bearer(me, 1)).status_code == 200
    assert client.get(f"{API}/users/me", headers=bearer(friend)).status_code == 200


def test_deleted_accounts_token_is_401(client, session, people):
    me = people[0]
    app.dependency_overrides.pop(get_current_user)
    headers = bearer(me)

    client.request(
        "DELETE", f"{API}/users/me", json={"confirm": "DELETE"}, headers=headers
    )

    assert client.get(f"{API}/users/me", headers=headers).status_code == 401


def test_the_download_is_prepared_first_and_kept_a_day(client, session, people):
    url = f"{API}/users/me/export"
    assert client.get(url).status_code == 404
    assert client.get(f"{url}/status").json()["status"] == "none"

    assert client.post(url).status_code == 202
    assert client.get(f"{url}/status").json()["status"] == "ready"

    export = session.get(DataExport, people[0].id, populate_existing=True)
    export.ready_at = datetime.utcnow() - timedelta(days=2)
    session.add(export)
    session.commit()
    assert client.get(f"{url}/status").json()["status"] == "none"
    assert client.get(url).status_code == 404
