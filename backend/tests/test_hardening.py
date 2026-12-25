"""Limits on what people can send, and what the server gives away."""

import logging
import subprocess
import sys
from datetime import timedelta
from importlib.metadata import version
from pathlib import Path
from unittest.mock import patch

import pytest
from sqlalchemy.exc import OperationalError
from sqlmodel import Session, select, text

from app.api.deps import get_current_admin_user, get_current_user, get_optional_user
from app.core.config import settings
from app.core.db import get_session
from app.core.destructive import confirm_destruction
from app.core.security import create_access_token
from app.main import app
from app.models.models import CanonicalRoute, User, UserRouteRating
from app.services import sections
from app.services.gpx import GpxError, parse_gpx
from app.services.trail_line import TrailLine
from tests.conftest import add_hike

API = "/api/v1"
ROOT = Path(__file__).resolve().parents[1]


def person(session, name="hard", **fields) -> User:
    user = User(display_name=name, username=f"hard_{name}", **fields)
    session.add(user)
    session.flush()
    return user


def trail(session, line="LINESTRING(0 0, 0 0.05)") -> CanonicalRoute:
    route = CanonicalRoute(name="Limit Trail", geometry=line)
    session.add(route)
    session.flush()
    return route


def gpx(points) -> bytes:
    body = "".join(f'<trkpt lat="{lat}" lon="{lon}"/>' for lon, lat in points)
    return f'<gpx version="1.1"><trk><trkseg>{body}</trkseg></trk></gpx>'.encode()


# --- GPX size ---


@pytest.mark.parametrize(
    "points, problem",
    [
        ([(0, 0), (0, 0.6)], "jumps more than 50 km"),
        ([(0, 0.4 * (i % 2)) for i in range(30)], "longer than 1,000 km"),
        ([(0, i % 2 / 10_000) for i in range(100_001)], "more than 100,000 points"),
    ],
)
def test_gpx_limits(points, problem):
    with pytest.raises(GpxError, match=problem):
        parse_gpx(gpx(points))


def test_trail_line_stays_small_for_huge_jumps():
    line = TrailLine([(0, 0), (170, 0)] * 100)

    assert len(line.points) < 102_000
    assert len(line.points) == len(line.at)


# --- Request bodies ---


def test_big_bodies_are_refused(client):
    big = b'{"email": "' + b"a" * 70_000 + b'"}'
    headers = {"content-type": "application/json"}

    declared = client.post(f"{API}/auth/email/start", content=big, headers=headers)
    # A generator is sent chunked, without a Content-Length
    chunks = (big[i : i + 1000] for i in range(0, len(big), 1000))
    chunked = client.post(f"{API}/strava/webhook", content=chunks, headers=headers)

    assert (declared.status_code, chunked.status_code) == (413, 413)
    assert "too large" in chunked.json()["detail"]


def test_api_answers_are_not_kept(client, session):
    """Browsers and proxies mustn't store what may be personal."""
    person(session)
    answers = [
        client.get(f"{API}/users/me"),
        client.get(f"{API}/users/me/export"),
        client.get(f"{API}/routes/search", params={"q": "limit"}),
        client.get(f"{API}/activities/not-an-id"),  # A refusal
        client.post(f"{API}/auth/email/verify", content=b"x" * 70_000),  # An early one
        client.get(
            f"{API}/strava/callback",
            params={"code": "x", "state": "https://elsewhere.test"},
        ),
    ]
    assert [a.headers.get("cache-control") for a in answers] == ["no-store"] * 6


def test_small_chunked_bodies_still_arrive(client, session):
    person(session)
    body = iter([b'{"display_name": ', b'"Chunked"}'])

    res = client.patch(
        f"{API}/users/me", content=body, headers={"content-type": "application/json"}
    )

    assert res.json()["display_name"] == "Chunked"


def test_gpx_keeps_its_own_limit(client, session):
    person(session)
    data = gpx([(5, i / 100_000) for i in range(3000)])
    assert len(data) > 64 * 1024

    res = client.post(f"{API}/activities/gpx", files={"file": ("a.gpx", data)})

    assert res.status_code == 200


def test_webhook_payload_is_not_logged(client, caplog):
    caplog.set_level(logging.DEBUG, logger="app")
    client.post(
        f"{API}/strava/webhook",
        json={
            "object_type": "athlete",
            "aspect_type": "update",
            "object_id": 7,
            "owner_id": 31337,
            "updates": {"title": "secret-title"},
        },
    )

    assert "31337" not in caplog.text and "secret-title" not in caplog.text


# --- Bad input ---


def test_nul_in_search_when_signed_out(client):
    app.dependency_overrides.pop(get_optional_user)

    res = client.get(f"{API}/routes/search?q=a%00b")

    assert res.status_code == 422
    assert "null" in res.json()["detail"]


@pytest.mark.parametrize("bad", ["a\\u0000b", "a\\ud800b"])
def test_unstorable_text_in_a_body(client, session, bad):
    person(session)

    res = client.patch(
        f"{API}/users/me",
        content='{"display_name": "%s"}' % bad,
        headers={"content-type": "application/json"},
    )

    assert res.status_code == 422


def test_escaped_backslash_is_not_a_nul(client, session):
    person(session)

    res = client.patch(f"{API}/users/me", json={"display_name": "a\\u0000b"})

    assert res.status_code == 200


def test_not_a_number_is_refused_cleanly(client, session):
    person(session)
    route = trail(session)

    res = client.post(
        f"{API}/routes/{route.id}/sections",
        content='{"start_m": NaN, "end_m": 900}',
        headers={"content-type": "application/json"},
    )

    assert res.status_code == 422


def test_display_name_limit(client, session):
    person(session)

    assert (
        client.patch(f"{API}/users/me", json={"display_name": "a" * 51}).status_code
        == 422
    )
    assert (
        client.patch(f"{API}/users/me", json={"display_name": "a" * 50}).status_code
        == 200
    )


@pytest.mark.parametrize(
    "path, most",
    [
        ("/ranking/leaderboard", 100),
        ("/ranking/trending", 100),
        ("/ranking/personal-leaderboard", 1000),
        ("/strava/activities", 100),
        ("/strava/feed", 100),
    ],
)
def test_page_sizes(client, session, path, most):
    person(session)

    for limit in (-1, 0, most + 1):
        assert client.get(f"{API}{path}", params={"limit": limit}).status_code == 422
    assert client.get(f"{API}{path}", params={"limit": most}).status_code == 200


# --- Reviews ---


def rank(client, route, comment=None, query=None, **params):
    return client.post(
        f"{API}/ranking/initialize-with-bucket",
        params={"route_id": route.id, "bucket": 3, **(query or {}), **params},
        json=None if comment is None else {"public_comment": comment},
    )


def test_review_in_the_body_and_on_a_retry(client, session):
    me = person(session)
    route = trail(session)
    add_hike(session, me.id, route.id)

    def saved():
        return session.get(UserRouteRating, (me.id, route.id)).public_comment

    assert rank(client, route, "  First  ").json() == {"status": "success"}
    assert saved() == "First"
    assert rank(client, route, "Reworded").json() == {"status": "already_ranked"}
    assert saved() == "Reworded"
    rank(client, route)  # Saying nothing keeps it
    assert saved() == "Reworded"
    rank(client, route, query={"public_comment": "Old client"})
    assert saved() == "Old client"


def test_review_length(client, session):
    me = person(session)
    route = trail(session)
    add_hike(session, me.id, route.id)

    assert rank(client, route, "a" * 2001).status_code == 422
    assert rank(client, route, query={"public_comment": "a" * 2001}).status_code == 422
    assert rank(client, route, "a" * 2000).status_code == 200


# --- Public trails and sections ---


def test_only_admins_promote_tracks(client, session):
    me = person(session)
    hike = add_hike(session, me.id, None)
    app.dependency_overrides.pop(get_current_admin_user)

    res = client.post(f"{API}/routes/promote-activity/{hike.id}?name=Mine")

    assert res.status_code == 403


def test_new_sections_are_rate_limited(client, session, monkeypatch):
    person(session)
    route = trail(session)
    monkeypatch.setattr(sections.new_sections, "limit", 1)

    def add(start, end):
        return client.post(
            f"{API}/routes/{route.id}/sections", json={"start_m": start, "end_m": end}
        )

    assert add(0, 1000).json()["created"] is True
    assert add(3000, 4000).status_code == 429
    assert add(0, 1000).json()["created"] is False  # Existing ones are free


# --- What the server gives away ---


def test_trending_limit_follows_the_proxy_header(client, monkeypatch):
    monkeypatch.setattr(settings, "CLIENT_IP_HEADER", "X-Real-IP")

    def ask(ip):
        return client.get(
            f"{API}/ranking/trending", headers={"X-Real-IP": ip}
        ).status_code

    assert {ask("203.0.113.1") for _ in range(30)} == {200}
    assert ask("203.0.113.1") == 429
    assert ask("203.0.113.2") == 200


def test_strava_errors_are_not_echoed(client, session):
    target = "app.api.v1.endpoints.strava.strava_service.exchange_code_for_token"
    with patch(target, side_effect=RuntimeError("internal-detail")):
        res = client.get(f"{API}/strava/callback", params={"code": "x"})

    assert res.status_code == 400
    assert "internal-detail" not in res.text


@pytest.mark.parametrize(
    "environment, served", [("production", False), ("development", True)]
)
def test_docs_only_in_development(environment, served):
    code = "from app.main import app; print(app.openapi_url is not None)"
    env = {
        "ENVIRONMENT": environment,
        "SECRET_KEY": "x" * 40,
        "STRAVA_MOCK": "false",
        "ALLOWED_REDIRECT_ORIGINS": "cairn-app://",
        "PATH": "/usr/local/bin:/usr/bin:/bin",
    }

    out = subprocess.run(
        [sys.executable, "-c", code], env=env, cwd=ROOT, capture_output=True, text=True
    )

    assert out.stdout.strip() == str(served), out.stderr


def test_health_checks_the_database(client):
    assert client.get("/health").status_code == 200

    class Down:
        def exec(self, *_):
            raise OperationalError("SELECT 1", {}, Exception("no server"))

    app.dependency_overrides[get_session] = Down

    assert client.get("/health").status_code == 503


def test_expired_token_is_401(client, session):
    me = person(session)
    app.dependency_overrides.pop(get_current_user)
    token = create_access_token(me.id, expires_delta=timedelta(minutes=-1))

    res = client.get(f"{API}/users/me", headers={"Authorization": f"Bearer {token}"})

    assert res.status_code == 401


# --- Scripts, database and dependencies ---


@pytest.mark.parametrize("module", ["app.wipe_db", "app.wipe_rankings"])
def test_wipes_refuse_outside_development(module):
    env = {
        "ENVIRONMENT": "production",
        # Nothing is there, so a script that didn't refuse could do no harm
        "DATABASE_URL": "postgresql://nobody:x@127.0.0.1:1/cairn_nowhere",
        "PATH": "/usr/local/bin:/usr/bin:/bin",
    }

    out = subprocess.run(
        [sys.executable, "-m", module, "--yes-really", "cairn_nowhere"],
        env=env,
        cwd=ROOT,
        capture_output=True,
        text=True,
    )

    assert out.returncode != 0
    assert "only runs in development" in out.stderr


def test_wipes_need_the_database_name(monkeypatch):
    monkeypatch.setattr(settings, "DATABASE_URL", "postgresql://u:p@h/the_db")

    for answer in ("wrong", ""):
        with pytest.raises(SystemExit):
            confirm_destruction("wipe", answer)
    with pytest.raises(SystemExit):  # No terminal to ask on
        confirm_destruction("wipe")
    confirm_destruction("wipe", "the_db")


def test_fix_alembic_is_gone():
    assert not (ROOT / "app" / "fix_alembic.py").exists()


def test_indexes_by_user(session: Session):
    names = session.exec(
        text("SELECT indexname FROM pg_indexes WHERE schemaname = 'public'")
    ).all()

    assert {"ix_activities_user_id", "ix_comparisons_user_id"} <= {n for (n,) in names}


def test_patched_multipart():
    assert tuple(map(int, version("python-multipart").split("."))) >= (0, 0, 18)


def test_tokens_are_not_part_of_the_profile(client, session):
    person(session)

    assert "token_version" not in client.get(f"{API}/users/me").json()
    assert session.exec(select(User.token_version)).first() == 0


def test_a_display_name_cannot_be_blanked(client, session):
    person(session)
    for blank in ("", "   "):
        res = client.patch(f"{API}/users/me", json={"display_name": blank})
        assert res.status_code == 422

    res = client.patch(f"{API}/users/me", json={"display_name": None})
    assert res.json()["display_name"] == "hard"
    res = client.patch(f"{API}/users/me", json={"display_name": "  Ana   B "})
    assert res.json()["display_name"] == "Ana B"
