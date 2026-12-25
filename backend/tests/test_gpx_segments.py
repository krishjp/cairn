"""Recordings with pauses and gaps: one <trkseg> for each stretch."""

import uuid
from datetime import datetime, timedelta

import pytest
from geoalchemy2.shape import from_shape, to_shape
from shapely.geometry import LineString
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


def test_times_follow_the_line():
    """A minute a point, ten minutes standing still, and a drive that isn't counted."""
    corner = [(5.0 + i * 0.0005, 5.005) for i in range(1, 6)]
    track = parse_gpx(gpx(walk(0, 10) + [(5.0, 5.005)] * 10 + corner, walk(30, 40)))
    assert len(track.times) == len(track.line.coords)
    assert track.times == sorted(track.times)
    assert track.times[0] == 0 and track.times[-1] == track.moving_time_s == 1500
    assert track.times[list(track.line.coords).index((5.0, 5.005))] == 600


def test_time_on_each_trail(client, session):
    """Ten minutes along one trail, ten along the next, and ten on neither."""
    session.add(User(display_name="Walker", username="each_walker"))

    def add_trail(name, *points):
        line = f"LINESTRING({', '.join(f'{x} {y}' for x, y in points)})"
        route = CanonicalRoute(name=name, geometry=line)
        session.add(route)
        session.flush()
        return route

    one = add_trail("One", (5.0, 5.0), (5.0, 5.005))
    two = add_trail("Two", (5.0, 5.005), (5.005, 5.005))
    path = walk(0, 10) + [(5.0 + i * 0.0005, 5.005) for i in range(1, 11)]
    path += [(5.005, 5.005 + i * 0.0005) for i in range(1, 11)]
    data = gpx(path)
    hike = upload(client, data)["activity"]
    assert "track_times" not in hike
    choice = {"trail_ids": [one.id, two.id]}
    chosen = client.post(f"{API}/activities/{hike['id']}/trails", json=choice)
    assert chosen.status_code == 200

    def shown():
        board = client.get(f"{API}/ranking/personal-leaderboard").json()["routes"]
        return {r["name"]: (r["distance_meters"], r["moving_time"]) for r in board}

    first = shown()
    # Each reaches up to 20 m, the width of a trail, past the corner
    assert first["One"] == (pytest.approx(573, abs=15), pytest.approx(620, abs=20))
    assert first["Two"] == (pytest.approx(590, abs=15), pytest.approx(640, abs=20))
    recording = session.get(Activity, uuid.UUID(hike["id"]))
    assert recording.moving_time == 1800  # The whole hike is still known

    # A hike uploaded before times were kept gets them by uploading it again
    recording.track_times = recording.on_trail_s = None
    for part in session.exec(select(Activity).where(Activity.part_of_id.is_not(None))):
        part.moving_time = None
    session.commit()
    assert shown()["Two"][1] is None
    assert upload(client, data)["already_logged"] is True
    assert shown() == first

    # On a trail picked by hand instead, the whole hike counts again
    client.post(
        f"{API}/strava/promote", params={"activity_id": hike["id"], "route_id": two.id}
    )
    assert recording.on_trail_m is None


def test_times_for_a_hike_saved_with_gps_errors(client, session):
    """Uploaded before those were left out, so its line isn't the file's line now."""
    user = User(display_name="Walker", username="early_walker")
    session.add(user)
    session.flush()
    # A point every 2 m, from side to side
    points = [(5.0 + i % 2 * 0.00002, 5.0 + i * 0.00002) for i in range(1001)]
    trkpts = "".join(
        f'<trkpt lat="{y}" lon="{x}">'
        f"<time>{(START + timedelta(seconds=2 * i)).isoformat()}Z</time></trkpt>"
        for i, (x, y) in enumerate(points)
    )
    data = f"<gpx><trk><trkseg>{trkpts}</trkseg></trk></gpx>".encode()
    hike = Activity(
        user_id=user.id,
        source="gpx",
        start_date=START,
        raw_polyline=from_shape(LineString(points), 4326),
    )
    session.add(hike)
    session.commit()

    assert upload(client, data)["already_logged"] is True

    session.refresh(hike)
    assert len(hike.track_times) == len(to_shape(hike.raw_polyline).coords)
    assert hike.track_times[-1] == pytest.approx(2000, abs=30)
