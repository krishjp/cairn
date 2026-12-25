"""Permits, closures and cautions on trails, and who can add them."""

import json
from datetime import date, datetime, timedelta

import pytest
from geoalchemy2.shape import from_shape
from shapely.geometry import LineString
from sqlmodel import select

from app.api.deps import get_current_admin_user
from app.load_notices import STARTER_FILE, load_notices
from app.main import app
from app.models.models import CanonicalRoute, TrailNotice, User, UserRouteRating
from app.services import notices, osm
from tests.conftest import add_hike
from tests.test_same_trail import RIM, relation, way

API = "/api/v1"
TODAY = date(2026, 7, 4)
PAGE = "https://www.example.gov/closures"
CLOSED = {
    "kind": "closure",
    "text": "Closed after a fire.",
    "source_url": PAGE,
    "checked_on": "2026-07-01",
}


@pytest.fixture(autouse=True)
def now(monkeypatch):
    def at(moment):
        monkeypatch.setattr(notices, "_now", lambda: moment)

    at(datetime(2026, 7, 4, 18))
    return at


@pytest.fixture
def trail(session):
    session.add(User(display_name="Ana", username="ana", is_admin=True))
    return add_trail(session, "Notice Test Trail")


def add_trail(session, name, lon=6, **fields):
    line = from_shape(LineString([(lon, 50), (lon, 50.05)]), srid=4326)
    route = CanonicalRoute(name=name, geometry=line, length_m=5560, **fields)
    session.add(route)
    session.flush()
    return route


def add(client, trail, **fields):
    return client.post(
        f"{API}/admin/trails/{trail.id}/notices", json={**CLOSED, **fields}
    )


def shown(client, trail):
    return client.get(f"{API}/ranking/route/{trail.id}").json()["notices"]


def found(client):
    results = client.get(f"{API}/routes/search", params={"q": "Notice Test"}).json()
    return {r["name"]: r["is_closed"] for r in results}


def test_a_trail_shows_its_notices_closures_first(client, trail):
    permit = add(client, trail, kind="permit", text=" Bring a permit. ").json()
    assert found(client) == {"Notice Test Trail": False}
    closure = add(client, trail, end_on="2026-12-31").json()
    assert shown(client, trail) == [closure, permit]
    assert closure == {
        **CLOSED,
        "id": closure["id"],
        "start_on": None,
        "end_on": "2026-12-31",
    }
    assert permit["text"] == "Bring a permit."
    assert found(client) == {"Notice Test Trail": True}


@pytest.mark.parametrize(
    "start,end,is_shown",
    [(0, 0, True), (None, 0, True), (0, None, True), (1, None, False)]
    + [(-9, -1, False), (-9, 9, True)],
)
def test_only_notices_in_force_are_shown(client, trail, start, end, is_shown):
    def day(offset):
        return None if offset is None else str(TODAY + timedelta(days=offset))

    add(client, trail, start_on=day(start), end_on=day(end))
    assert bool(shown(client, trail)) == is_shown
    assert found(client) == {"Notice Test Trail": is_shown}
    assert len(client.get(f"{API}/admin/notices").json()) == 1  # Admins see it anyway


def test_the_first_and_last_day_are_those_where_the_trail_is(client, session, now):
    session.add(User(display_name="Ana", username="ana", is_admin=True))
    california = add_trail(session, "Notice Test West", lon=-119.5)
    japan = add_trail(session, "Notice Test East", lon=139.7)
    for route in (california, japan):
        add(client, route, start_on="2026-07-04", end_on="2026-07-04")

    def closed_at(*moment):
        now(datetime(2026, 7, *moment))
        for route in (california, japan):
            assert bool(shown(client, route)) == found(client)[route.name]
        return [name for name, is_closed in found(client).items() if is_closed]

    assert closed_at(3, 14) == []  # 11 pm on the 3rd in Japan
    assert closed_at(3, 16) == ["Notice Test East"]
    assert closed_at(4, 5) == ["Notice Test East"]  # 10 pm on the 3rd in California
    # 9 am on the 4th in California, and 1 am on the 5th in Japan
    assert closed_at(4, 16, 30) == ["Notice Test West"]
    assert closed_at(5, 6) == ["Notice Test West"]  # 11 pm on the 4th
    assert closed_at(5, 10) == []


def test_a_section_has_the_notices_of_its_trail(client, session, trail):
    part = {"parent_id": trail.id, "start_m": 0, "end_m": 1000}
    section = add_trail(session, "Notice Test Start", **part)
    whole = add(client, trail).json()
    assert shown(client, section) == [whole]
    assert found(client) == {"Notice Test Trail": True, "Notice Test Start": True}
    client.post(f"{API}/admin/notices/{whole['id']}/end")
    own = add(client, section).json()
    assert shown(client, section) == [own]
    assert shown(client, trail) == []
    assert found(client) == {"Notice Test Trail": False, "Notice Test Start": True}


def test_comparison_cards_say_which_trail_is_closed(client, session, trail):
    user = session.info["added_users"][0]
    other = add_trail(session, "Other Notice Trail")
    for route in (trail, other):
        add_hike(session, user.id, route.id)
        session.add(UserRouteRating(user_id=user.id, canonical_route_id=route.id))
    session.flush()
    add(client, other)
    url = f"{API}/ranking/next-pair"
    pair = client.get(url, params={"fixed_route_id": trail.id}).json()
    assert pair["status"] == "COMPARE"
    assert pair["route_a"]["is_closed"] is False
    assert pair["route_b"]["is_closed"] is True


def test_edit_and_end_a_notice(client, trail):
    url = f"{API}/admin/notices/{add(client, trail).json()['id']}"
    changed = {**CLOSED, "kind": "caution", "checked_on": "2026-07-04"}
    assert client.put(url, json=changed).status_code == 200
    (notice,) = shown(client, trail)
    assert (notice["kind"], notice["checked_on"]) == ("caution", "2026-07-04")
    (listed,) = client.get(f"{API}/admin/notices").json()
    assert listed["trail"] == {"id": trail.id, "name": trail.name}

    for _ in range(2):  # Fine to send twice
        assert client.post(f"{url}/end").status_code == 200
    assert shown(client, trail) == client.get(f"{API}/admin/notices").json() == []
    assert client.put(url, json=changed).status_code == 409


@pytest.mark.parametrize(
    "fields",
    [
        {"source_url": "javascript:alert(1)"},
        {"source_url": "ftp://example.gov/closures"},
        {"source_url": "example.gov"},
        {"source_url": None},
        {"kind": "rumour"},
        {"text": "  "},
        {"text": "x" * 301},
        {"checked_on": None},
        {"checked_on": "2026-07-06"},  # Nobody has checked it tomorrow
        {"start_on": "2026-07-02", "end_on": "2026-07-01"},
    ],
)
def test_bad_notices_are_refused(client, trail, fields):
    assert add(client, trail, **fields).status_code == 422
    assert shown(client, trail) == []


def test_unknown_trails_and_notices(client, trail):
    assert client.post(f"{API}/admin/trails/0/notices", json=CLOSED).status_code == 404
    assert client.put(f"{API}/admin/notices/0", json=CLOSED).status_code == 404
    assert client.post(f"{API}/admin/notices/0/end").status_code == 404


def test_only_admins_manage_notices(client, session, trail):
    id = add(client, trail).json()["id"]
    session.info["added_users"][0].is_admin = False
    app.dependency_overrides.pop(get_current_admin_user)
    answers = [
        client.get(f"{API}/admin/notices"),
        add(client, trail),
        client.put(f"{API}/admin/notices/{id}", json=CLOSED),
        client.post(f"{API}/admin/notices/{id}/end"),
    ]
    assert {a.status_code for a in answers} <= {401, 403}
    assert len(shown(client, trail)) == 1


def test_importing_again_keeps_notices(client, session):
    session.add(User(display_name="Ana", username="ana"))
    path = way(901, "Rim Trail", RIM)
    osm.import_trails([path], None, session)
    trail = session.exec(select(CanonicalRoute)).one()
    notice = add(client, trail).json()
    # The same again, then as a hiking route, which gives the trail another OSM id
    for element, osm_id in ((path, 901), (relation(77, "The Rim", RIM), 77)):
        osm.import_trails([element], None, session)
        (again,) = session.exec(
            select(CanonicalRoute).execution_options(populate_existing=True)
        ).all()
        assert (again.id, again.osm_id) == (trail.id, osm_id)
        assert shown(client, again) == [notice]


def test_starter_notices_load_once(session, now):
    now(datetime(2026, 12, 26))
    entries = json.loads(STARTER_FILE.read_text())
    ids = [e["osm_id"] for e in entries]
    # Every one is found under either sign
    for i, entry in enumerate(entries):
        sign = -1 if i % 2 else 1
        add_trail(session, f"{entry['trail']} Trail", osm_id=sign * entry["osm_id"])
    assert load_notices(entries, session) == len(entries) == len(set(ids))
    # An ended one doesn't come back
    first = session.exec(select(TrailNotice)).first()
    notices.end_notice(first.id, session)
    assert load_notices(entries, session) == 0
    assert len(session.exec(select(TrailNotice)).all()) == len(entries)


def test_starter_notices_skip_a_trail_that_only_shares_the_number(session, now):
    now(datetime(2026, 12, 26))
    entry = json.loads(STARTER_FILE.read_text())[0]
    add_trail(session, "Some Other Path", osm_id=-entry["osm_id"])
    assert load_notices([entry], session) == 0
