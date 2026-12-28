"""Routes that hikers name, from sending one in to an admin's answer."""

from datetime import datetime, timedelta

import pytest
from geoalchemy2.shape import from_shape, to_shape
from shapely.geometry import LineString
from sqlmodel import select

from app.api.deps import get_current_admin_user, get_current_user
from app.main import app
from app.models.models import Activity, CanonicalRoute, RouteProposal, User
from app.services import proposals
from app.services.gpx import parse_gpx

API = "/api/v1"
# 3.3 km north, then 1.1 km east
LOOP = [(6, 50), (6, 50.01), (6, 50.02), (6, 50.03), (6.0156, 50.03)]


@pytest.fixture
def me(session):
    user = User(display_name="Hiker", username="names_routes")
    session.add(user)
    session.commit()
    app.dependency_overrides[get_current_user] = lambda: user
    return user


@pytest.fixture
def record(session, me):
    def record(points=LOOP, source="gpx", user=me, **fields):
        line = from_shape(LineString(points), 4326)
        hike = Activity(user_id=user.id, source=source, raw_polyline=line, **fields)
        session.add(hike)
        session.commit()
        return hike

    return record


@pytest.fixture
def send(client):
    def send(hike, name="Ridge and Boat loop"):
        url = f"{API}/activities/{hike.id}/proposal"
        return client.put(url, json={"name": name})

    return send


def answer(client, hike, action, **body):
    return client.post(f"{API}/admin/proposals/{hike.id}/{action}", json=body)


def waiting(client):
    return client.get(f"{API}/admin/proposals").json()


def to_sort(client):
    board = client.get(f"{API}/ranking/personal-leaderboard").json()
    return board["unmatched_activities"]


def test_approved_under_another_name(client, session, record, send):
    hike = record()
    assert send(hike, "  Ridge and boat ").json() == {
        "name": "Ridge and boat",
        "status": "pending",
        "note": None,
    }
    # Nobody else can find it yet
    assert client.get(f"{API}/routes/search?q=ridge").json() == []
    assert to_sort(client)[0]["proposal"]["status"] == "pending"
    (item,) = waiting(client)["items"]
    assert (item["name"], item["username"]) == ("Ridge and boat", "names_routes")

    done = answer(client, hike, "approve", name="Ridge & Boat Loop")
    assert done.status_code == 200
    route_id = done.json()["route_id"]
    assert answer(client, hike, "approve", name="Again").json() == done.json()

    assert waiting(client) == {"total": 0, "items": []}
    assert to_sort(client) == []
    (found,) = client.get(f"{API}/routes/search?q=ridge").json()
    assert (found["id"], found["name"]) == (route_id, "Ridge & Boat Loop")
    params = {"route_id": route_id, "bucket": 3}
    ranked = client.post(f"{API}/ranking/initialize-with-bucket", params=params)
    assert ranked.json() == {"status": "success"}


def test_ends_are_left_off(client, session, record, send):
    hike = record()
    send(hike)
    item = waiting(client)["items"][0]
    route_id = answer(client, hike, "approve", name="Loop").json()["route_id"]
    line = to_shape(session.get(CanonicalRoute, route_id).geometry)
    for (lon, lat), shown in ((LOOP[0], item["line"][0]), (LOOP[-1], item["line"][-1])):
        # 200 m is about 0.0018 degrees of latitude
        assert abs(shown[0] - lon) + abs(shown[1] - lat) > 0.0017
    assert line.distance(LineString([LOOP[0], LOOP[0]])) > 0.0017


def test_another_hiker_matches_an_approved_route(client, session, record, send):
    hike = record()
    other = User(display_name="Other", username="names_other")
    session.add(other)
    session.commit()
    same = record(user=other)
    app.dependency_overrides[get_current_user] = lambda: other
    assert to_sort(client)[0]["suggestion"] is None  # Checked, and nothing found
    app.dependency_overrides[get_current_user] = lambda: session.get(User, hike.user_id)
    send(hike)
    route_id = answer(client, hike, "approve", name="Loop").json()["route_id"]

    app.dependency_overrides[get_current_user] = lambda: other
    suggestion = to_sort(client)[0]["suggestion"]
    assert suggestion["trail"]["id"] == route_id and suggestion["is_whole"]
    assert session.get(Activity, same.id).canonical_route_id is None


def test_declined_then_sent_again(client, record, send):
    hike = record()
    send(hike)
    assert answer(client, hike, "decline", note=" It's Boat Trail ").status_code == 200
    assert to_sort(client)[0]["proposal"] == {
        "name": "Ridge and Boat loop",
        "status": "declined",
        "note": "It's Boat Trail",
    }
    assert answer(client, hike, "approve", name="Loop").status_code == 409
    assert send(hike, "Other name").json()["note"] is None
    assert waiting(client)["total"] == 1


def test_withdrawn_or_settled_otherwise(client, session, record, send):
    first, second = record(), record()
    send(first), send(second)
    assert client.get(f"{API}/admin/proposals?limit=0").json() == {
        "total": 2,
        "items": [],
    }
    assert client.delete(f"{API}/activities/{first.id}/proposal").status_code == 200
    assert answer(client, first, "approve", name="Loop").status_code == 404
    client.post(f"{API}/strava/ignore", params={"activity_id": str(second.id)})
    assert waiting(client)["total"] == 0
    assert answer(client, second, "approve", name="Loop").status_code == 409


def test_admin_sees_trails_it_goes_along(client, session, record, send):
    line = from_shape(LineString([(6, 50), (6, 50.03)]), 4326)
    session.add(CanonicalRoute(name="Boat", geometry=line))
    session.commit()
    send(record())
    (trail,) = waiting(client)["items"][0]["trails"]
    assert trail["name"] == "Boat" and trail["covered"] == 1
    assert trail["share"] == pytest.approx(0.75, abs=0.03)


@pytest.mark.parametrize(
    "fields",
    [
        {"source": "strava", "strava_activity_id": 5},
        {"track_breaks": [2]},  # 1.1 km without a recording
        {"points": [(6, 50), (6, 50.005)]},
    ],
)
def test_hikes_that_cant_become_a_route(session, record, send, fields):
    assert send(record(**fields)).status_code == 400
    assert session.exec(select(RouteProposal)).all() == []


def test_a_pause_is_fine(record, send):
    points = [(6, 50), (6, 50.01), (6, 50.0105), (6, 50.03)]  # 55 m
    assert send(record(points, track_breaks=[2])).status_code == 200


@pytest.mark.parametrize("name", ["", "  a ", "x" * 101])
def test_names_have_a_sensible_length(record, send, name):
    assert send(record(), name).status_code == 422


def test_only_own_hikes_and_only_admins(client, session, record, send):
    other = User(display_name="Other", username="names_other")
    session.add(other)
    session.commit()
    theirs, mine = record(user=other), record()
    assert send(theirs).status_code == 404
    url = f"{API}/activities/{theirs.id}/proposal"
    assert client.delete(url).status_code == 404

    send(mine)
    app.dependency_overrides.pop(get_current_admin_user)
    assert client.get(f"{API}/admin/proposals").status_code == 403
    assert answer(client, mine, "approve", name="Loop").status_code == 403
    assert answer(client, mine, "decline").status_code == 403


def test_limited_per_hour(monkeypatch, record, send):
    monkeypatch.setattr(proposals.new_proposals, "limit", 1)
    assert send(record()).status_code == 200
    assert send(record()).status_code == 429


def test_goes_with_the_account(client, session, me, record, send):
    send(record())
    client.post(f"{API}/users/me/export")
    hike = client.get(f"{API}/users/me/export").json()["hikes"][0]
    assert hike["named_route"]["name"] == "Ridge and Boat loop"
    body = {"confirm": "DELETE"}
    assert client.request("DELETE", f"{API}/users/me", json=body).status_code == 204
    assert session.exec(select(RouteProposal)).all() == []


def with_drive_home():
    """2.2 km north on foot in 40 minutes, then 6.6 km east by car in six."""
    walk = [(6.0, 5.0 + i * 0.0005) for i in range(41)]
    drive = [(6.0 + i * 0.001, 5.02) for i in range(1, 61)]
    times = [i * 60 for i in range(41)] + [2400 + i * 6 for i in range(1, 61)]
    return walk + drive, times


def test_a_drive_home_is_left_off(client, session, record, send):
    """Its end would be where they live, on a public map."""
    points, times = with_drive_home()
    hike = record(points, track_times=times, distance=8877, moving_time=2760)
    assert send(hike).status_code == 200

    (shown,) = waiting(client)["items"]
    assert shown["length_m"] == pytest.approx(2211 - 400, abs=20)
    assert answer(client, hike, "approve", name="Ridge").status_code == 200

    session.expire_all()
    route = session.get(CanonicalRoute, hike.canonical_route_id)
    assert max(x for x, _ in to_shape(route.geometry).coords) == pytest.approx(6.0)
    page = client.get(f"{API}/activities/{hike.id}").json()
    assert page["distance"] == pytest.approx(1811, abs=60)
    assert page["moving_time"] < 2400


def test_the_longest_walk_between_drives(client, record, send):
    """A walk to the car, a drive, and the hike."""
    points, times = with_drive_home()
    to_car = [(5.9, 5.0), (5.9, 5.0005)]
    drive = [(5.9 + i * 0.001, 5.0) for i in range(1, 101)]
    before = [0, 60] + [60 + i * 6 for i in range(1, 101)]
    hike = record(
        to_car + drive + points, track_times=before + [t + 700 for t in times]
    )
    assert send(hike).status_code == 200

    (shown,) = waiting(client)["items"]
    assert shown["length_m"] == pytest.approx(2211 - 400, abs=20)


def test_times_added_later_can_show_a_drive(client, session, me, record, send):
    """Two short walks with a drive between them, saved before times were kept."""
    start = datetime(2026, 5, 1, 9)
    walk = [((7.0, 5.0 + i * 0.0005), i * 60) for i in range(11)]
    drive = [((7.0 + i * 0.001, 5.005), 600 + i * 6) for i in range(1, 61)]
    back = [((7.06, 5.005 + i * 0.0005), 960 + i * 60) for i in range(1, 11)]
    track = walk + drive + back
    points = "".join(
        f'<trkpt lat="{y}" lon="{x}">'
        f"<time>{(start + timedelta(seconds=t)).isoformat()}Z</time></trkpt>"
        for (x, y), t in track
    )
    file = f'<gpx version="1.1"><trk><trkseg>{points}</trkseg></trk></gpx>'
    line = parse_gpx(file.encode()).line
    hike = record(line.coords, start_date=start)
    assert send(hike).status_code == 200
    assert waiting(client)["total"] == 1

    again = {"file": ("hike.gpx", file.encode())}
    assert client.post(f"{API}/activities/gpx", files=again).json()["already_logged"]

    session.expire_all()
    assert hike.track_times
    assert waiting(client)["total"] == 0  # Went back to its hiker, with the reason
    assert "too short" in session.get(RouteProposal, hike.id).note


# North along one path, with 550 m not recorded
GAPPY = [(6, 50), (6, 50.01), (6, 50.015), (6, 50.02), (6, 50.03)]


@pytest.fixture
def gappy(record):
    proposals._estimates.clear()
    return record(points=GAPPY, track_breaks=[3])


def way(*points, kind="path", first=1):
    return {
        "nodes": list(range(first, first + len(points))),
        "geometry": [{"lon": lon, "lat": lat} for lon, lat in points],
        "tags": {"highway": kind},
    }


# The mapped path across the gap bends a little to the east
BEND = way((6, 50.015), (6.001, 50.0175), (6, 50.02))


def mapped(monkeypatch, *ways):
    asked = []

    def fetch(a, b):
        asked.append((a, b))
        return list(ways)

    monkeypatch.setattr(proposals.gap_fill, "fetch_ways", fetch)
    return asked


def preview(client, hike):
    return client.get(f"{API}/activities/{hike.id}/proposal/preview")


def test_a_gap_is_estimated_for_the_hiker_to_agree_to(
    client, session, gappy, send, monkeypatch
):
    asked = mapped(monkeypatch, BEND)
    assert send(gappy).status_code == 400  # Never filled in without being asked
    shown = preview(client, gappy).json()
    start, end = shown["estimate"]["start_m"], shown["estimate"]["end_m"]
    assert 500 < end - start < 700
    assert any(lon > 6.0009 for lon, _, _ in shown["line"])

    url = f"{API}/activities/{gappy.id}/proposal"
    body = {"name": "North path", "estimate_id": shown["estimate"]["id"]}
    assert client.put(url, json=body).status_code == 200
    assert len(asked) == 1  # What was shown is what is sent
    # A new name keeps the estimate
    assert send(gappy, "The north path").status_code == 200
    assert waiting(client)["items"][0]["estimate"]["end_m"] == pytest.approx(end)

    admin = session.get(User, gappy.user_id)
    app.dependency_overrides[get_current_admin_user] = lambda: admin
    assert answer(client, gappy, "approve", name="North path").status_code == 200
    route = session.exec(select(CanonicalRoute)).one()
    assert any(lon > 6.0009 for lon, _ in to_shape(route.geometry).coords)
    session.refresh(gappy)
    assert len(to_shape(gappy.raw_polyline).coords) == len(GAPPY)  # As recorded


def test_another_estimate_than_the_one_shown_is_refused(client, gappy, monkeypatch):
    mapped(monkeypatch, BEND)
    url = f"{API}/activities/{gappy.id}/proposal"
    body = {"name": "North path", "estimate_id": "0000000000000000"}
    assert client.put(url, json=body).status_code == 409


@pytest.mark.parametrize(
    "ways",
    [
        [],
        # A path that goes a very long way round
        [way((6, 50.015), (6.02, 50.0175), (6, 50.02))],
        # Paths at both ends that don't meet
        [way((6, 50.015), (6, 50.016)), way((6, 50.019), (6, 50.02), first=10)],
    ],
)
def test_no_believable_path_no_estimate(client, gappy, monkeypatch, ways):
    mapped(monkeypatch, *ways)
    res = preview(client, gappy)
    assert res.status_code == 400 and "no mapped path" in res.json()["detail"]


def test_a_footpath_is_taken_over_a_road_of_about_the_same_length():
    road = way((6, 50.015), (6.0009, 50.0175), (6, 50.02), kind="service")
    path = way((6, 50.015), (6.001, 50.0175), (6, 50.02), first=10)
    path["nodes"] = [1, 10, 3]  # Leaves and rejoins where the road does
    found = proposals.gap_fill.find_path((6, 50.015), (6, 50.02), [road, path])
    assert max(lon for lon, _ in found) == 6.001


def test_a_hike_without_a_gap_asks_no_map(client, record, monkeypatch):
    asked = mapped(monkeypatch)
    assert preview(client, record()).json() == {"estimate": None}
    assert asked == []
