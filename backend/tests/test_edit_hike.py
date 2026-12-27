import uuid
from datetime import datetime

import pytest

from app.models.models import Activity
from tests.test_flow_fixes import API, as_user, person, trail


def logged(client, session, day="2026-05-01"):
    hiker = person(session, "hiker")
    route = trail(session)
    as_user(hiker)
    body = {"route_id": route.id, "hiked_on": day, "moving_time": 3600}
    hike = client.post(f"{API}/activities/manual", json=body).json()["activity"]
    client.post(
        f"{API}/ranking/initialize-with-bucket",
        params={"route_id": route.id, "bucket": 3, "activity_id": hike["id"]},
        json={},
    )
    return route, f"{API}/activities/{hike['id']}"


def test_a_hand_logged_hike_takes_a_new_day_and_time(client, session):
    _, url = logged(client, session)
    done = client.put(url, json={"hiked_on": "2026-04-02", "moving_time": 5400})

    assert done.status_code == 200
    page = client.get(url).json()
    assert page["start_date"].startswith("2026-04-02")
    assert page["moving_time"] == 5400


def test_no_future_day_or_one_already_logged(client, session):
    route, url = logged(client, session)
    other = {"route_id": route.id, "hiked_on": "2026-05-02"}
    client.post(f"{API}/activities/manual", json=other)

    assert client.put(url, json={"hiked_on": "2999-01-01"}).status_code == 400
    assert client.put(url, json={"hiked_on": "2026-05-02"}).status_code == 409


def test_only_the_hiker_changes_it(client, session):
    _, url = logged(client, session)
    as_user(person(session, "other"))

    assert client.put(url, json={"hiked_on": "2026-04-02"}).status_code == 404


def uploaded(client, session, text):
    as_user(person(session, "walker"))
    files = {"file": ("walk.gpx", text, "application/gpx+xml")}
    made = client.post(f"{API}/activities/gpx", files=files)
    assert made.status_code == 200, made.text
    return made.json()


def saved(session, upload):
    session.expire_all()
    return session.get(Activity, uuid.UUID(upload["activity"]["id"]))


def walk(times):
    points = "".join(
        f'<trkpt lat="{34.05 + i / 2000}" lon="-118.55">'
        + (f"<time>2026-05-01T17:{i:02d}:00Z</time>" if times else "")
        + "</trkpt>"
        for i in range(12)
    )
    return f"<gpx><trk><trkseg>{points}</trkseg></trk></gpx>"


@pytest.mark.parametrize("times", [True, False])
def test_an_upload_keeps_the_corrected_day_when_sent_again(client, session, times):
    first = uploaded(client, session, walk(times))
    url = f"{API}/activities/{first['activity']['id']}"

    done = client.put(url, json={"hiked_on": "2026-04-02", "moving_time": 5400})

    assert done.status_code == 200
    files = {"file": ("walk.gpx", walk(times), "application/gpx+xml")}
    again = client.post(f"{API}/activities/gpx", files=files).json()
    assert again["activity"]["id"] == first["activity"]["id"]
    hike = saved(session, first)
    assert hike.start_date == datetime(2026, 4, 2, 12)
    assert hike.moving_time == 5400 and hike.elapsed_time is None


def test_changing_only_the_day_keeps_the_measured_time(client, session):
    first = uploaded(client, session, walk(True))
    url = f"{API}/activities/{first['activity']['id']}"
    measured = saved(session, first).elapsed_time

    client.put(url, json={"hiked_on": "2026-04-02"})

    assert saved(session, first).elapsed_time == measured == 660
