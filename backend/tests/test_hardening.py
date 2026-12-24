"""Limits on what people can send, and what the server gives away."""

import logging
from datetime import timedelta

import pytest
from sqlmodel import Session, select, text

from app.api.deps import get_current_user
from app.core.security import create_access_token
from app.main import app
from app.models.models import User
from app.services.gpx import GpxError, parse_gpx
from app.services.trail_line import TrailLine

API = "/api/v1"


def person(session, name="hard", **fields) -> User:
    user = User(display_name=name, username=f"hard_{name}", **fields)
    session.add(user)
    session.flush()
    return user


def gpx(points) -> bytes:
    body = "".join(f'<trkpt lat="{lat}" lon="{lon}"/>' for lon, lat in points)
    return f'<gpx version="1.1"><trk><trkseg>{body}</trkseg></trk></gpx>'.encode()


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


def test_expired_token_is_401(client, session):
    me = person(session)
    app.dependency_overrides.pop(get_current_user)
    token = create_access_token(me.id, expires_delta=timedelta(minutes=-1))

    res = client.get(f"{API}/users/me", headers={"Authorization": f"Bearer {token}"})

    assert res.status_code == 401


def test_indexes_by_user(session: Session):
    names = session.exec(
        text("SELECT indexname FROM pg_indexes WHERE schemaname = 'public'")
    ).all()

    assert {"ix_activities_user_id", "ix_comparisons_user_id"} <= {n for (n,) in names}


def test_tokens_are_not_part_of_the_profile(client, session):
    person(session)

    assert "token_version" not in client.get(f"{API}/users/me").json()
    assert session.exec(select(User.token_version)).first() == 0
