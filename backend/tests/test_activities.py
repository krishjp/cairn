from datetime import date, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from geoalchemy2.shape import from_shape, to_shape
from shapely.geometry import LineString
from sqlmodel import Session, select

from app.core.config import settings
from app.main import app
from app.api.deps import get_current_user
from app.models.models import Activity, CanonicalRoute, User
from app.services.gpx import GpxError, parse_gpx
from app.services.matching import match_activity_to_route

# About 1.1 km due north, far from any seeded trail
TRAIL = [(-140.0, 10.0 + i * 0.001) for i in range(11)]


def make_gpx(points, start="2026-05-01T09:00:00Z", step_s=60, name="Morning ridge"):
    first = datetime.fromisoformat(start.replace("Z", "+00:00")) if start else None
    body = ""
    for i, (lon, lat) in enumerate(points):
        stamp = (first + timedelta(seconds=i * step_s)).isoformat() if first else None
        body += f'<trkpt lat="{lat}" lon="{lon}">'
        body += f"<time>{stamp}</time></trkpt>" if stamp else "</trkpt>"
    return (
        '<?xml version="1.0"?><gpx xmlns="http://www.topografix.com/GPX/1/1">'
        f"<trk><name>{name}</name><trkseg>{body}</trkseg></trk></gpx>"
    ).encode()


def upload(client: TestClient, data: bytes):
    return client.post("/api/v1/activities/gpx", files={"file": ("hike.gpx", data)})


@pytest.fixture
def me(session: Session) -> User:
    user = User(display_name="Hiker", username="activity_hiker")
    session.add(user)
    session.flush()
    return user


@pytest.fixture
def trail(session: Session) -> CanonicalRoute:
    route = CanonicalRoute(
        name="Test Ridge", geometry=from_shape(LineString(TRAIL), srid=4326)
    )
    session.add(route)
    session.flush()
    return route


# --- Logging by hand ---


def log(client, trail, day="2026-05-01"):
    return client.post(
        "/api/v1/activities/manual", json={"route_id": trail.id, "hiked_on": day}
    )


def test_log_then_rank(client, session, me, trail):
    res = log(client, trail)

    assert res.status_code == 200
    assert res.json()["route_id"] == trail.id
    assert res.json()["activity"]["start_date"].startswith("2026-05-01")
    activity = session.exec(select(Activity).where(Activity.user_id == me.id)).one()
    assert activity.source == "manual"
    assert activity.raw_polyline is None

    pair = client.get("/api/v1/ranking/next-pair", params={"fixed_route_id": trail.id})
    assert pair.json()["status"] == "FIRST_HIKE"
    client.post(
        "/api/v1/ranking/initialize-with-bucket",
        params={"route_id": trail.id, "bucket": 3},
    )
    board = client.get("/api/v1/ranking/personal-leaderboard").json()
    assert [(r["name"], r["is_ranked"]) for r in board["routes"]] == [
        ("Test Ridge", True)
    ]
    feed = client.get("/api/v1/strava/feed").json()["activities"]
    assert [a["trail_name"] for a in feed] == ["Test Ridge"]


def test_logging_twice_keeps_one(client, session, me, trail):
    log(client, trail)
    assert log(client, trail).json()["already_logged"] is True
    assert log(client, trail, "2026-05-02").json()["already_logged"] is False
    assert len(session.exec(select(Activity)).all()) == 2


def test_log_with_a_time(client, session, me, trail):
    def log_time(seconds):
        body = {"route_id": trail.id, "hiked_on": "2026-05-01", "moving_time": seconds}
        return client.post("/api/v1/activities/manual", json=body)

    def shown():
        board = client.get("/api/v1/ranking/personal-leaderboard").json()
        return [r["moving_time"] for r in board["routes"]]

    for impossible in (0, -60, 10**9):
        assert log_time(impossible).status_code == 422
    assert log(client, trail).json()["activity"]["moving_time"] is None
    # The same hike again adds or corrects its time, and leaving it out keeps it
    assert log_time(9000).json()["already_logged"] is True
    assert shown() == [9000]
    log(client, trail)
    assert shown() == [9000]


def test_log_rejects_bad_input(client, session, me, trail):
    future = (date.today() + timedelta(days=3)).isoformat()
    assert log(client, trail, future).status_code == 400
    assert log(client, trail, "0001-01-01").status_code == 400
    missing = client.post(
        "/api/v1/activities/manual", json={"route_id": -1, "hiked_on": "2026-05-01"}
    )
    assert missing.status_code == 404
    assert session.exec(select(Activity)).all() == []


def test_trackless_activity_is_not_matched_or_promoted(client, session, me, trail):
    activity_id = log(client, trail).json()["activity"]["id"]

    assert match_activity_to_route(activity_id, session=session) is None
    res = client.post(
        f"/api/v1/routes/promote-activity/{activity_id}", params={"name": "New"}
    )
    assert res.status_code == 400


# --- GPX files ---


def test_gpx_on_a_trail_is_matched(client, session, me, trail):
    res = upload(client, make_gpx(TRAIL))

    assert res.status_code == 200
    body = res.json()
    assert body["route_id"] == trail.id
    assert "raw_polyline" not in body["activity"]
    activity = session.exec(select(Activity)).one()
    assert activity.source == "gpx"
    assert activity.name == "Morning ridge"
    assert activity.distance == pytest.approx(1106, abs=5)
    assert activity.moving_time == 600
    assert activity.start_date == datetime(2026, 5, 1, 9)
    assert to_shape(activity.raw_polyline).geom_type == "LineString"


def test_gpx_off_trail_goes_to_staging(client, me, trail):
    res = upload(client, make_gpx([(-141.0, 10.0), (-141.0, 10.01)], step_s=600))

    assert res.json()["route_id"] is None
    board = client.get("/api/v1/ranking/personal-leaderboard").json()
    assert [a["name"] for a in board["unmatched_activities"]] == ["Morning ridge"]


def test_same_gpx_twice_keeps_one(client, session, me, trail):
    upload(client, make_gpx(TRAIL))
    assert upload(client, make_gpx(TRAIL)).json()["already_logged"] is True
    assert len(session.exec(select(Activity)).all()) == 1


def test_same_start_time_elsewhere_is_another_hike(client, session, me, trail):
    upload(client, make_gpx(TRAIL))
    res = upload(client, make_gpx([(-141.0, 10.0), (-141.0, 10.01)]))
    assert res.json()["already_logged"] is False
    assert len(session.exec(select(Activity)).all()) == 2


def test_gpx_size_cap(client, me, monkeypatch):
    monkeypatch.setattr(settings, "GPX_MAX_BYTES", 500)
    # Just over the file cap, and over the cap for the whole request
    for size in (501, 50_000):
        assert upload(client, b"x" * size).status_code == 413


def test_gpx_needs_sign_in(client):
    app.dependency_overrides.pop(get_current_user)
    assert upload(client, make_gpx(TRAIL)).status_code == 401


def test_gpx_pauses_do_not_count_as_moving():
    data = make_gpx([TRAIL[0], TRAIL[1], TRAIL[1], TRAIL[2]])
    assert parse_gpx(data).moving_time_s == 120


def test_gpx_gap_between_segments_is_not_hiked():
    data = make_gpx(TRAIL[:2] + [(-139.0, 10.0), (-139.0, 10.001)])
    split = data.replace(
        b'<trkpt lat="10.0" lon="-139.0">',
        b'</trkseg><trkseg><trkpt lat="10.0" lon="-139.0">',
    )
    assert parse_gpx(split).distance_m == pytest.approx(221, abs=2)


def test_gpx_without_times():
    track = parse_gpx(make_gpx(TRAIL, start=None))
    assert track.start is None and track.moving_time_s is None


BOMB = b"""<?xml version="1.0"?><!DOCTYPE gpx [<!ENTITY a "aaaaaaaaaa">
<!ENTITY b "&a;&a;&a;&a;&a;&a;&a;&a;">]><gpx><trk><name>&b;</name></trk></gpx>"""
XXE = b"""<?xml version="1.0"?><!DOCTYPE gpx [<!ENTITY x SYSTEM "file:///etc/passwd">]>
<gpx><trk><name>&x;</name></trk></gpx>"""


@pytest.mark.parametrize(
    "data",
    [
        b"",
        b"not xml",
        b"<html></html>",
        b"<gpx></gpx>",
        b'<gpx><rte><rtept lat="1" lon="1"/><rtept lat="2" lon="2"/></rte></gpx>',
        make_gpx([(0, 0)]),
        make_gpx([(0, 0), (0, 0)]),
        make_gpx([(0, 0), (0, "nan")]),
        make_gpx([(0, 0), (0, 95)]),
        make_gpx([(0, 0), ("x", 1)]),
        b'<?xml version="1.0" encoding="bogus"?><gpx/>',
        BOMB,
        XXE,
    ],
)
def test_bad_gpx_is_refused(data):
    with pytest.raises(GpxError):
        parse_gpx(data)
