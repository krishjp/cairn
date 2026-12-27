"""Reporting and blocking, and the words that are refused."""

import uuid
from datetime import datetime

import pytest
from sqlmodel import Session, select

from app.api.deps import get_current_admin_user, get_current_user
from app.core.security import create_access_token
from app.main import app
from app.models.models import CanonicalRoute, Report, User
from app.services.content_filter import is_refused
from tests.conftest import add_hike

API = "/api/v1"


@pytest.fixture(autouse=True)
def real_sign_in(client):
    """These tests are about who is asking, so not the stand-in of conftest.py."""
    app.dependency_overrides.pop(get_current_user, None)
    app.dependency_overrides.pop(get_current_admin_user, None)


def _hiker(session: Session, **fields) -> tuple[User, dict]:
    user = User(username=f"mod_{uuid.uuid4().hex[:8]}", display_name="Mod", **fields)
    session.add(user)
    session.flush()
    token = create_access_token(user.id, version=user.token_version)
    return user, {"Authorization": f"Bearer {token}"}


def _reviewed(client, session: Session):
    writer, as_writer = _hiker(session)
    trail = CanonicalRoute(
        name="Report Ridge", geometry="SRID=4326;LINESTRING(0 0,0.01 0.01)"
    )
    session.add(trail)
    session.flush()
    hike = add_hike(session, writer.id, trail.id, start_date=datetime(2026, 5, 1))
    response = client.post(
        f"{API}/ranking/initialize-with-bucket",
        params={"route_id": trail.id, "bucket": 3, "activity_id": hike.id},
        json={"public_comment": "Lovely"},
        headers=as_writer,
    )
    assert response.status_code == 200, response.text
    return writer, as_writer, trail, hike


def test_blocking_hides_each_from_the_other(client, session):
    writer, as_writer, trail, hike = _reviewed(client, session)
    reader, as_reader = _hiker(session)
    assert (
        client.get(f"{API}/activities/{hike.id}", headers=as_reader).status_code == 200
    )
    client.post(f"{API}/users/follow/{writer.id}", headers=as_reader)

    assert (
        client.post(f"{API}/blocks/{writer.id}", headers=as_reader).status_code == 204
    )
    assert (
        client.get(f"{API}/activities/{hike.id}", headers=as_reader).status_code == 404
    )
    page = client.get(f"{API}/ranking/route/{trail.id}", headers=as_reader).json()
    assert page["reviews"] == {"friends": [], "global": []}
    profile = client.get(f"{API}/users/{writer.id}/profile", headers=as_reader).json()
    assert profile["is_blocked"] and not profile["can_view"]
    assert profile["followers"] == 0
    # The one blocked can't find or follow them
    gone = client.get(f"{API}/users/{reader.id}/profile", headers=as_writer)
    assert gone.status_code == 404
    follow = client.post(f"{API}/users/follow/{reader.id}", headers=as_writer)
    assert follow.status_code == 404
    listed = client.get(f"{API}/blocks", headers=as_reader).json()
    assert [each["id"] for each in listed] == [str(writer.id)]

    client.delete(f"{API}/blocks/{writer.id}", headers=as_reader)
    assert (
        client.get(f"{API}/activities/{hike.id}", headers=as_reader).status_code == 200
    )


def test_reports_are_answered_by_an_admin(client, session):
    writer, as_writer, trail, hike = _reviewed(client, session)
    reader, as_reader = _hiker(session)
    _, as_admin = _hiker(session, is_admin=True)
    body = {"activity_id": str(hike.id), "reason": "spam"}

    for _ in range(2):
        assert (
            client.post(f"{API}/reports", json=body, headers=as_reader).status_code
            == 204
        )
    assert (
        client.post(f"{API}/reports", json=body, headers=as_writer).status_code == 400
    )
    assert client.get(f"{API}/admin/reports", headers=as_reader).status_code == 403
    waiting = client.get(f"{API}/admin/reports", headers=as_admin).json()
    assert waiting["total"] == 1
    assert waiting["reports"][0]["text"] == "Lovely"

    report_id = waiting["reports"][0]["id"]
    removed = client.post(f"{API}/admin/reports/{report_id}/remove", headers=as_admin)
    assert removed.status_code == 204
    assert session.exec(select(Report)).all() == []
    shown = client.get(f"{API}/activities/{hike.id}", headers=as_reader).json()
    assert shown["review"] is None


def test_a_refused_review_is_not_saved(client, session):
    _, as_writer, trail, hike = _reviewed(client, session)
    response = client.put(
        f"{API}/ranking/comment/{trail.id}",
        json={"public_comment": "kys"},
        headers=as_writer,
    )
    assert response.status_code == 400


def test_refuses_slurs_and_not_place_names():
    assert is_refused("kys")
    assert is_refused("Kill yourself")
    assert not is_refused("Great hike, damn steep")
    assert not is_refused("Spice Trail past Kikelomo and Scunthorpe")
    assert not is_refused(None)
