"""Recordings with pauses and gaps: one <trkseg> for each stretch."""

from datetime import datetime, timedelta

import pytest
from sqlmodel import Session, select

from app.models.models import Activity, CanonicalRoute, User
from app.services.gpx import GpxError, parse_gpx

API = "/api/v1"
START = datetime(2026, 5, 1, 9)


def walk(first: int, last: int) -> list[tuple[float, float]]:
    """Points north along the trail, 0.0005 degrees (about 55 m) apart."""
    return [(5.0, 5.0 + i * 0.0005) for i in range(first, last + 1)]


def gpx(*segments, pause=timedelta(hours=1)) -> bytes:
    """A minute between points, and `pause` between segments."""
    at, body = START, ""
    for points in segments:
        body += "<trkseg>"
        for lon, lat in points:
            body += (
                f'<trkpt lat="{lat}" lon="{lon}"><time>{at.isoformat()}Z</time></trkpt>'
            )
            at += timedelta(minutes=1)
        body += "</trkseg>"
        at += pause - timedelta(minutes=1)
    return f'<gpx version="1.1"><trk>{body}</trk></gpx>'.encode()


@pytest.fixture
def trail(session: Session):
    session.add(User(display_name="Walker", username="seg_walker"))
    route = CanonicalRoute(
        name="Straight Trail", geometry="LINESTRING(5 5, 5 5.02)", length_m=2212.0
    )
    session.add(route)
    session.flush()
    return route


def upload(client, data):
    res = client.post(f"{API}/activities/gpx", files={"file": ("a.gpx", data)})
    assert res.status_code == 200, res.text
    return res.json()


def test_gaps_count_in_neither_time_nor_distance():
    whole = parse_gpx(gpx(walk(0, 10)))
    # Ten minutes' walking, a pause and a drive of 1.1 km, ten minutes more
    split = parse_gpx(gpx(walk(0, 10), walk(30, 40)))

    assert split.moving_time_s == 2 * whole.moving_time_s == 1200
    assert split.distance_m == pytest.approx(2 * whole.distance_m, abs=1)
    assert split.start == START
    assert split.breaks == [2]  # Both ends of the gap are kept


def test_pause_without_moving_still_matches(client, session, trail):
    body = upload(client, gpx(walk(0, 15), walk(15, 30), walk(30, 40)))

    assert body["route_id"] == trail.id
    assert session.exec(select(Activity.track_breaks)).one() is None


def test_short_gap_still_matches(client, session, trail):
    body = upload(client, gpx(walk(0, 18), walk(22, 40)))

    assert body["route_id"] == trail.id
    assert session.exec(select(Activity.track_breaks)).one() == [2]


def test_long_gap_is_not_hiked(client, session, trail):
    """Only the ends were walked. A line across the middle would match the trail."""
    body = upload(client, gpx(walk(0, 4), walk(36, 40)))

    assert body["route_id"] is None
    assert body["suggestion"] is None
    assert body["activity"]["distance"] == pytest.approx(442, abs=3)
    assert "track_breaks" not in body["activity"]


def test_gap_is_left_out_of_the_suggested_part(client, session, trail):
    body = upload(client, gpx(walk(0, 22), walk(36, 40)))

    assert body["route_id"] is None
    assert body["suggestion"]["end_m"] == pytest.approx(1217, abs=40)


def test_export_splits_at_gaps(client, session, trail):
    upload(client, gpx(walk(0, 4), walk(36, 40)))

    track = client.get(f"{API}/users/me/export").json()["hikes"][0]["track"]

    assert track["type"] == "MultiLineString"
    assert [len(line) for line in track["coordinates"]] == [2, 2]


def test_track_with_gaps_is_not_published(client, session, trail):
    activity_id = upload(client, gpx(walk(0, 4), walk(36, 40)))["activity"]["id"]

    res = client.post(
        f"{API}/routes/promote-activity/{activity_id}", params={"name": "False"}
    )

    assert res.status_code == 400


def test_jumps_between_segments():
    far = [(5.0, 6.0), (5.0, 6.001)]  # 110 km north
    assert parse_gpx(gpx(walk(0, 4), far)).distance_m < 400

    with pytest.raises(GpxError, match="jumps more than 200 km"):
        parse_gpx(gpx(walk(0, 4), [(5.0, 7.0), (5.0, 7.001)]))
    with pytest.raises(GpxError, match="jumps more than 50 km"):
        parse_gpx(gpx(walk(0, 4) + far))


def one_segment(*points) -> bytes:
    """(minutes, step along the trail) for each point, all in one <trkseg>."""
    body = "".join(
        f'<trkpt lat="{5.0 + i * 0.0005}" lon="5.0">'
        f"<time>{(START + timedelta(minutes=minute)).isoformat()}Z</time></trkpt>"
        for minute, i in points
    )
    return f'<gpx version="1.1"><trk><trkseg>{body}</trkseg></trk></gpx>'.encode()


def test_stop_inside_a_segment_is_a_gap():
    """Strava writes one segment even when recording stopped and went on elsewhere."""
    track = parse_gpx(
        one_segment(
            *[(i, i) for i in range(11)], *[(130 + i, 30 + i) for i in range(11)]
        )
    )
    split = parse_gpx(gpx(walk(0, 10), walk(30, 40)))
    assert track.breaks == split.breaks == [2]
    assert track.distance_m == split.distance_m
    assert track.moving_time_s == split.moving_time_s


def test_rest_in_one_place_is_not_a_gap():
    track = parse_gpx(
        one_segment(
            *[(i, i) for i in range(11)], *[(120 + i, 10 + i) for i in range(11)]
        )
    )
    assert track.breaks == []
    assert track.moving_time_s == 1200


def test_gps_leap_is_not_hiked():
    # 1.1 km in six seconds, on a track with a point every minute
    points = [(i, i) for i in range(11)] + [(10.1 + i, 30 + i) for i in range(11)]
    track = parse_gpx(one_segment(*points))
    assert track.breaks == [2]
    assert track.distance_m == pytest.approx(1106, abs=2)


def test_tracker_with_few_points_has_no_gaps():
    """Some satellite trackers save a point every ten minutes."""
    track = parse_gpx(one_segment(*[(i * 10, i * 10) for i in range(12)]))
    assert track.breaks == []
    assert track.distance_m == pytest.approx(6082, abs=5)
