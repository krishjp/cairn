"""Closures that parks publish: reading them, suggesting notices, and the answers."""

from datetime import date, datetime, timedelta, timezone

import pytest
import requests
from geoalchemy2.shape import from_shape
from shapely.geometry import LineString
from sqlmodel import select

from app.api.deps import get_current_admin_user
from app.check_closures import check_closures
from app.main import app
from app.models.models import (
    CanonicalRoute,
    ClosureSuggestion,
    TrailNotice,
    TrailPoint,
    User,
)
from app.services import notices, park_closures

API = "/api/v1"
STRING, DATE = "esriFieldTypeString", "esriFieldTypeDate"
ICE = "The Icy Trail is closed near the top, with no view, due to ice and rockfall."
# North along a meridian in California. 0.01 degrees of latitude is 1112 m.
WEST = -119.5
YOSEMITE_LINES, YOSEMITE_ALERTS, SMOKIES = "/12", "/11", "GRSM_TRAILS"


def at(text):
    """Milliseconds, as the service writes a time given in UTC."""
    moment = datetime.fromisoformat(text).replace(tzinfo=timezone.utc)
    return int(moment.timestamp() * 1000)


def path(start, end, lon=WEST):
    return [[lon, 50 + start], [lon, 50 + (start + end) / 2], [lon, 50 + end]]


def closed(name="Icy Trail", line=None, start="2026-11-27T16:00", end=None):
    return {
        "attributes": {
            "trail": name,
            "starttime": start and at(start),
            "endtime": end and at(end),
        },
        "geometry": {"paths": [line or path(0.02, 0.04)]},
    }


def alert(title="Icy Trail Closure", words=ICE, lat=50.03, end=None):
    return {
        "attributes": {
            "alert": title,
            "description": words,
            "url": "https://www.nps.gov/yose/planyourvisit/conditions.htm",
            "starttime": at("2026-11-27T16:00"),
            "endtime": end and at(end),
        },
        "geometry": {"x": WEST, "y": lat},
    }


def piece(name="Icy Trail", access="Closed", notes=None, line=None):
    return {
        "attributes": {"TRAILNAME": name, "ACCESS": access, "NOTES": notes},
        "geometry": {"paths": [line or path(0, 0.04)]},
    }


class Park:
    """Stands in for the map service."""

    def __init__(self):
        dates = {"starttime": DATE, "endtime": DATE}
        alerts = {"alert": STRING, "description": STRING, "url": STRING, **dates}
        smokies = {"TRAILNAME": STRING, "ACCESS": STRING, "NOTES": STRING}
        self.layers = {
            YOSEMITE_LINES: ["esriGeometryPolyline", {"trail": STRING, **dates}, []],
            YOSEMITE_ALERTS: ["esriGeometryPoint", alerts, []],
            SMOKIES: ["esriGeometryPolyline", smokies, []],
        }
        self.broken = {}  # What a layer answers instead
        self.asked = 0

    def put(self, layer, *features):
        self.layers[layer][2] = list(features)

    def get(self, url, params, headers, timeout):
        self.asked += 1
        assert url.startswith("https://services1.arcgis.com/")
        layer = next(k for k in self.layers if k in url)
        shape, fields, features = self.layers[layer]
        about = {
            "geometryType": shape,
            "fields": [{"name": n, "type": t} for n, t in fields.items()],
        }
        if not url.endswith("/query"):
            data = about
        else:  # As the service does, which leaves the fields out of an empty answer
            data = {"features": features, **(about if features else {})}
        data = self.broken.get(layer, data)
        if isinstance(data, Exception):
            raise data
        response = requests.Response()
        response.status_code = 200
        response.json = lambda: data
        return response


@pytest.fixture(autouse=True)
def park(monkeypatch):
    park = Park()
    park.put(YOSEMITE_LINES, closed())
    park.put(YOSEMITE_ALERTS, alert())
    monkeypatch.setattr(park_closures.requests, "get", park.get)
    return park


@pytest.fixture(autouse=True)
def now(monkeypatch):
    def set_now(moment):
        monkeypatch.setattr(notices, "_now", lambda: moment)
        aware = moment.replace(tzinfo=timezone.utc)
        monkeypatch.setattr(park_closures, "now", lambda: aware)

    set_now(datetime(2026, 12, 1, 20))
    return set_now


@pytest.fixture
def trail(session):
    session.add(User(display_name="Ana", username="ana", is_admin=True))
    return add_trail(session, "Icy Trail")


def add_trail(session, name, line=None, points=(), **fields):
    shape = LineString(line or path(0, 0.1))
    route = CanonicalRoute(
        name=name, geometry=from_shape(shape, 4326), length_m=11120, **fields
    )
    session.add(route)
    session.flush()
    for place, metres in points:
        session.add(
            TrailPoint(
                route_id=route.id, name=place, kind="viewpoint", distance_m=metres
            )
        )
    session.flush()
    return route


def waiting(client):
    return client.get(f"{API}/admin/closures").json()["items"]


def answer(client, item, action, **changes):
    body = {"version": item["version"]}
    if action == "publish":
        body |= {k: item[k] for k in ("kind", "text", "start_on", "end_on")}
    url = f"{API}/admin/closures/{item['id']}/{action}"
    return client.post(url, json=body | changes)


def shown(client, trail):
    return client.get(f"{API}/ranking/route/{trail.id}").json()["notices"]


def rows(session):
    """Everything the check saves, to see that nothing changed."""
    session.expire_all()
    found = [
        session.exec(select(table).order_by(table.id)).all()
        for table in (ClosureSuggestion, TrailNotice)
    ]
    return [[row.model_dump() for row in table] for table in found]


def test_a_closed_part_is_suggested_and_says_which(client, session, trail):
    session.add(
        TrailPoint(route_id=trail.id, name="Ice Pass", kind="pass", distance_m=4400)
    )
    assert check_closures(session)
    (item,) = waiting(client)
    assert item["kind"] == "caution"
    assert item["text"] == (
        "Closed from mile 1.4 to Ice Pass (mile 2.8) due to ice and rockfall."
    )
    assert item["words"] == ICE
    assert (item["start_on"], item["end_on"]) == ("2026-11-27", None)
    assert item["seen_on"] == "2026-12-01"
    assert item["trail"]["name"] == "Icy Trail"
    # Nobody but an admin publishes it
    assert shown(client, trail) == []


def test_running_it_again_changes_nothing(client, session, trail):
    check_closures(session)
    before = rows(session)
    check_closures(session)
    assert rows(session) == before
    for action in ("publish", "dismiss"):
        session.exec(select(ClosureSuggestion)).one().status = "pending"
        session.flush()
        assert answer(client, waiting(client)[0], action).status_code == 200
        before = rows(session)
        check_closures(session)
        assert rows(session) == before
        assert waiting(client) == []


@pytest.mark.parametrize(
    "words,kind",
    [
        ("", "closure"),
        ("The Icy Trail is closed due to ice.", "closure"),
        ("The Icy Trail is closed to all users due to damage.", "closure"),
        ("The Icy Trail is closed above the bridge.", "caution"),
        ("Only open for the first two miles.", "caution"),
    ],
)
def test_all_of_a_trail_is_only_closed_if_nothing_says_a_part(
    client, session, park, trail, words, kind
):
    park.put(YOSEMITE_LINES, closed(line=path(0, 0.0995)))
    park.put(YOSEMITE_ALERTS, alert(words=words))
    check_closures(session)
    (item,) = waiting(client)
    assert item["kind"] == kind
    if kind == "caution":
        assert item["text"] == words


def test_leaving_more_than_a_little_open_is_a_part(client, session, park, trail):
    park.put(YOSEMITE_LINES, closed(line=path(0, 0.097)))
    park.put(YOSEMITE_ALERTS)
    check_closures(session)
    (item,) = waiting(client)
    assert (item["kind"], item["text"]) == (
        "caution",
        "Closed from the start of the trail to mile 6.7.",
    )


def test_pieces_are_joined_and_others_named_apart(client, session, park, trail):
    pieces = (0.01, 0.02), (0.02, 0.03), (0.05, 0.06)
    park.put(YOSEMITE_LINES, *(closed(line=path(*p)) for p in pieces))
    park.put(YOSEMITE_ALERTS)
    check_closures(session)
    (item,) = waiting(client)
    assert (
        item["text"]
        == "Closed from mile 0.7 to mile 2.1 and from mile 3.5 to mile 4.1."
    )


def test_place_and_name_decide_which_trails(client, session, park, trail):
    add_trail(session, "Icy Trail", path(0, 0.1, lon=WEST + 0.1))  # Elsewhere
    add_trail(session, "Next Trail", path(0, 0.1, lon=WEST + 0.001))  # 70 m away
    long = add_trail(session, "Grand Tour", path(-0.1, 0.2))  # Along all of it
    # Meets it for 330 m
    add_trail(session, "Side Trail", path(0.037, 0.1))
    known = add_trail(session, "Frozen Way", path(0.037, 0.1), aliases="The Icy Trail")
    check_closures(session)
    assert {i["trail"]["id"] for i in waiting(client)} == {trail.id, long.id, known.id}


def test_a_section_is_not_asked_about(client, session, trail):
    part = {"parent_id": trail.id, "start_m": 0, "end_m": 5560}
    add_trail(session, "Icy Start", path(0, 0.05), **part)
    check_closures(session)
    assert len(waiting(client)) == 1


def test_only_sections_that_touch_a_closed_part_have_its_notice(client, session, trail):
    def section(name, start_m, end_m):
        line = path(start_m / 111200, end_m / 111200)
        part = {"parent_id": trail.id, "start_m": start_m, "end_m": end_m}
        return add_trail(session, name, line, **part)

    low, high = section("Icy Start", 0, 4000), section("Icy End", 6000, 11120)
    check_closures(session)
    (item,) = waiting(client)
    answer(client, item, "publish")
    (notice,) = shown(client, low)
    assert notice["text"] == f"{item['text']} Miles are along Icy Trail."
    assert shown(client, trail)[0]["text"] == item["text"]
    assert shown(client, high) == []
    # In an admin's own words it may be about more
    words = {"text": "Ice on much of the trail.", "source_url": item["source_url"]}
    fields = {"kind": "caution", "checked_on": "2026-12-01"} | words
    client.put(f"{API}/admin/notices/{notice['id']}", json=fields)
    assert [n["text"] for n in shown(client, high)] == [words["text"]]


@pytest.mark.parametrize(
    "start,end,days",
    [
        # Half past eleven in the evening in California is the next day in UTC
        ("2026-11-28T07:30", "2027-03-02T07:30", ("2026-11-27", "2027-03-01")),
        # Midnight there: closed from that day, and until the day before
        ("2026-11-27T08:00", "2027-03-02T08:00", ("2026-11-27", "2027-03-01")),
        # In summer time
        ("2026-07-01T06:59", "2027-07-02T07:00", ("2026-06-30", "2027-07-01")),
        (None, None, (None, None)),
    ],
)
def test_dates_are_the_parks(client, session, park, trail, start, end, days):
    park.put(YOSEMITE_LINES, closed(start=start, end=end))
    check_closures(session)
    (item,) = waiting(client)
    assert (item["start_on"], item["end_on"]) == days


def test_a_closure_that_the_park_left_after_its_end_is_over(
    client, session, park, trail
):
    park.put(YOSEMITE_LINES, closed(end="2026-12-01T07:00"))
    check_closures(session)
    assert waiting(client) == []


def test_publish_with_other_words(client, session, trail):
    check_closures(session)
    (item,) = waiting(client)
    written = {"kind": "caution", "text": "Closed at the top.", "end_on": "2027-04-01"}
    assert answer(client, item, "publish", **written).status_code == 200
    (notice,) = shown(client, trail)
    assert notice["text"] == "Closed at the top."
    assert notice["end_on"] == "2027-04-01"
    # The link and the day come from the check
    assert notice["source_url"] == item["source_url"]
    assert notice["checked_on"] == "2026-12-01"
    assert answer(client, item, "publish").status_code == 409  # Only once
    assert len(shown(client, trail)) == 1


@pytest.mark.parametrize(
    "changes", [{"text": " "}, {"kind": "rumour"}, {"end_on": "2026-01-01"}]
)
def test_bad_words_and_dates_are_refused(client, session, trail, changes):
    check_closures(session)
    assert answer(client, waiting(client)[0], "publish", **changes).status_code == 422
    assert len(waiting(client)) == 1


@pytest.mark.parametrize("first", ["publish", "dismiss"])
def test_an_answered_closure_is_asked_again_when_it_changes(
    client, session, park, trail, first
):
    check_closures(session)
    answer(client, waiting(client)[0], first)
    park.put(YOSEMITE_LINES, closed(line=path(0.0205, 0.0405)))  # Drawn 56 m on
    check_closures(session)
    assert waiting(client) == []
    before = shown(client, trail)

    park.put(YOSEMITE_LINES, closed(line=path(0.02, 0.06)))
    check_closures(session)
    (item,) = waiting(client)
    assert item["text"].startswith("Closed from mile 1.4 to mile 4.1")
    assert shown(client, trail) == before
    assert [item["notice"]] == (before or [None])
    answer(client, item, "publish")
    (notice,) = shown(client, trail)  # Changed, not added
    assert notice["text"] == item["text"]


def test_an_answer_is_for_what_the_admin_saw(client, session, park, trail):
    check_closures(session)
    (old,) = waiting(client)
    park.put(YOSEMITE_LINES, closed(line=path(0.02, 0.06)))
    check_closures(session)
    for action in ("publish", "dismiss"):
        assert answer(client, old, action).status_code == 409
    assert len(waiting(client)) == 1


def test_a_closure_that_is_gone_suggests_ending_its_notice(
    client, session, park, trail
):
    check_closures(session)
    answer(client, waiting(client)[0], "publish")
    own = {
        "kind": "permit",
        "text": "Bring a permit.",
        "source_url": "https://www.nps.gov/yose",
        "checked_on": "2026-12-01",
    }
    client.post(f"{API}/admin/trails/{trail.id}/notices", json=own)
    park.put(YOSEMITE_LINES)
    check_closures(session)
    (item,) = waiting(client)
    assert item["is_gone"] and item["notice"]["kind"] == "caution"
    assert len(item["other_notices"]) == 1
    assert len(shown(client, trail)) == 2  # Until an admin says so
    assert answer(client, item, "publish").status_code == 409
    assert answer(client, item, "end").status_code == 200
    assert [n["kind"] for n in shown(client, trail)] == ["permit"]
    assert waiting(client) == []
    # Next winter it is a new closure
    park.put(YOSEMITE_LINES, closed())
    check_closures(session)
    assert waiting(client)[0]["notice"] is None


def test_a_notice_can_be_kept_when_its_closure_is_gone(client, session, park, trail):
    check_closures(session)
    answer(client, waiting(client)[0], "publish")
    park.put(YOSEMITE_LINES)
    check_closures(session)
    answer(client, waiting(client)[0], "dismiss")
    check_closures(session)
    assert waiting(client) == []
    assert len(shown(client, trail)) == 1
    park.put(YOSEMITE_LINES, closed())  # Back as it was
    check_closures(session)
    assert waiting(client) == []
    park.put(YOSEMITE_LINES)
    check_closures(session)
    assert len(waiting(client)) == 1


def test_nothing_to_end_when_no_notice_is_up(client, session, park, trail):
    check_closures(session)
    park.put(YOSEMITE_LINES)
    check_closures(session)  # Before anyone answered
    assert waiting(client) == [] and rows(session) == [[], []]

    park.put(YOSEMITE_LINES, closed())
    check_closures(session)
    notice = answer(client, waiting(client)[0], "publish").json()
    client.post(f"{API}/admin/notices/{notice['id']}/end")
    check_closures(session)
    assert waiting(client) == []  # Ended by an admin, who isn't asked again
    park.put(YOSEMITE_LINES)
    check_closures(session)
    assert waiting(client) == []


@pytest.mark.parametrize(
    "layer,wrong",
    [
        (YOSEMITE_LINES, requests.ConnectionError()),
        (YOSEMITE_ALERTS, requests.Timeout()),
        (YOSEMITE_LINES, {"error": {"code": 400}}),
        (YOSEMITE_LINES, {"features": []}),  # Not described as before
        (YOSEMITE_LINES, []),
        (YOSEMITE_LINES, {"features": None}),
        (YOSEMITE_LINES, {"features": [closed()], "fields": []}),
    ],
)
def test_a_park_that_fails_changes_nothing_and_says_so(
    client, session, park, trail, capsys, layer, wrong
):
    check_closures(session)
    answer(client, waiting(client)[0], "publish")
    before = rows(session)
    park.broken[layer] = wrong
    capsys.readouterr()
    assert not check_closures(session)
    said = capsys.readouterr().out
    assert "Yosemite: Couldn't check" in said and "Nothing was changed" in said
    assert "Great Smoky Mountains: Nothing new." in said  # The others still are
    assert rows(session) == before


def test_a_closure_that_cannot_be_read_is_not_taken_for_over(
    client, session, park, trail
):
    check_closures(session)
    before = rows(session)
    odd = closed()
    odd["geometry"] = None
    park.put(YOSEMITE_LINES, odd)
    assert not check_closures(session)
    assert rows(session) == before


def test_the_smokies_note_wins_over_their_whole_pieces(client, session, park, trail):
    park.put(YOSEMITE_LINES)
    note = "Trail only open for first two miles. It is closed beyond Mouse Creek Falls."
    park.put(SMOKIES, piece(notes=note), piece(access="Caution", line=path(0.05, 0.1)))
    check_closures(session)
    (item,) = waiting(client)
    assert (item["kind"], item["text"]) == ("caution", note)
    assert item["source_url"].startswith("https://www.nps.gov/grsm/")

    park.put(SMOKIES, piece())
    check_closures(session)
    (item,) = waiting(client)
    assert item["text"] == "Closed from the start of the trail to mile 2.8."


def test_an_unknown_status_in_the_smokies_is_a_changed_format(session, park, trail):
    park.put(SMOKIES, piece(access="CLOSED"))
    assert not check_closures(session)


def test_long_notes_are_not_cut_into_saying_the_whole_trail(
    client, session, park, trail
):
    park.put(YOSEMITE_LINES)
    notes = "The trail is closed. " + "The first mile is open, " + "and so on " * 40
    park.put(SMOKIES, piece(notes=notes, line=path(0, 0.1)))
    check_closures(session)
    (item,) = waiting(client)
    assert item["kind"] == "caution" and item["text"].startswith("Part of this trail")


def test_pages_never_ask_the_park(client, session, park, trail):
    check_closures(session)
    asked = park.asked
    waiting(client)
    answer(client, waiting(client)[0], "publish")
    shown(client, trail)
    client.get(f"{API}/admin/notices")
    assert park.asked == asked


def test_old_notices_are_due_until_marked_as_checked(client, session, trail, now):
    check_closures(session)
    answer(client, waiting(client)[0], "publish")
    url = f"{API}/admin/notices"
    due_on = date(2026, 12, 1) + timedelta(days=notices.CHECK_AGAIN_DAYS)
    # 11 pm in California the day before, then noon on the day
    now(datetime(due_on.year, due_on.month, due_on.day, 7))
    (notice,) = client.get(url).json()
    assert (notice["is_due"], notice["is_over"]) == (False, False)
    assert notice["is_shown"] is True
    now(datetime(due_on.year, due_on.month, due_on.day, 20))
    check_closures(session)
    (notice,) = client.get(url).json()
    # The park still has it, but only an admin says that it was checked
    assert (notice["is_due"], notice["seen_on"]) == (True, str(due_on))
    assert notice["checked_on"] == "2026-12-01"

    res = client.post(f"{url}/{notice['id']}/checked")
    assert res.json()["checked_on"] == str(due_on)
    (notice,) = client.get(url).json()
    assert notice["is_due"] is False
    client.post(f"{url}/{notice['id']}/end")
    assert client.post(f"{url}/{notice['id']}/checked").status_code == 409
    assert client.post(f"{url}/0/checked").status_code == 404


def test_a_notice_past_its_last_day_is_over_not_due(client, session, trail, now):
    check_closures(session)
    answer(client, waiting(client)[0], "publish", end_on="2026-12-24")
    now(datetime(2027, 6, 1))
    (notice,) = client.get(f"{API}/admin/notices").json()
    assert (notice["is_due"], notice["is_over"]) == (False, True)
    assert notice["is_shown"] is False


def test_only_admins_see_and_answer(client, session, trail):
    check_closures(session)
    (item,) = waiting(client)
    session.info["added_users"][0].is_admin = False
    app.dependency_overrides.pop(get_current_admin_user)
    answers = [
        client.get(f"{API}/admin/closures"),
        *(answer(client, item, a) for a in ("publish", "end", "dismiss")),
        client.post(f"{API}/admin/notices/1/checked"),
    ]
    assert {a.status_code for a in answers} == {403}
    assert shown(client, trail) == []
