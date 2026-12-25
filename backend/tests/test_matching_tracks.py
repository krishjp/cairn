"""Matching recordings as phones and trackers really make them."""

from datetime import datetime, timedelta

import numpy as np
import pytest
from sqlmodel import select

from app.models.models import Activity, CanonicalRoute, User
from app.services import strava
from app.services.gpx import parse_gpx
from app.services.trail_line import geodesic_length

API = "/api/v1"
START = datetime(2026, 5, 1, 9)
M = 1 / 111_000  # Degrees in a metre, near the equator
WALK = 1.2  # Metres a second


def line(*corners, step=6.0):
    """Points every few metres along straight lines between corners in metres."""
    points = [corners[0]]
    for a, b in zip(corners, corners[1:]):
        a, b = np.array(a, float), np.array(b, float)
        count = max(int(np.hypot(*(b - a)) / step), 1)
        points += [tuple(a + (b - a) * i / count) for i in range(1, count + 1)]
    return points


def degrees(points):
    return [(float(5 + x * M), float(5 + y * M)) for x, y in points]


def timed(points, speed=WALK, start=0.0):
    """(x, y, seconds) at a steady speed."""
    seconds, result = start, [(*points[0], start)]
    for a, b in zip(points, points[1:]):
        seconds += float(np.hypot(b[0] - a[0], b[1] - a[1])) / speed
        result.append((*b, seconds))
    return result


def gpx(points) -> bytes:
    body = "".join(
        f'<trkpt lat="{5 + y * M:.7f}" lon="{5 + x * M:.7f}">'
        f"<time>{(START + timedelta(seconds=s)).isoformat()}Z</time></trkpt>"
        for x, y, s in points
    )
    return f'<gpx version="1.1"><trk><trkseg>{body}</trkseg></trk></gpx>'.encode()


@pytest.fixture
def me(session):
    user = User(display_name="Hiker", username="tracks_hiker")
    session.add(user)
    session.flush()
    return user


@pytest.fixture
def add(session, me):
    def add(name, points):
        text = ", ".join(f"{x} {y}" for x, y in degrees(points))
        route = CanonicalRoute(name=name, geometry=f"LINESTRING({text})")
        session.add(route)
        session.flush()
        return route

    return add


@pytest.fixture
def upload(client):
    def upload(points):
        res = client.post(
            f"{API}/activities/gpx", files={"file": ("a.gpx", gpx(points))}
        )
        assert res.status_code == 200, res.text
        return res.json()

    return upload


def test_jumps_are_not_hiked(add, upload):
    """A position 100 m off now and then, as under cliffs."""
    trail = add("Valley", [(0, 0), (0, 2000)])
    walk = timed(line((0, 0), (0, 2000), step=12))
    for i in range(10, len(walk) - 1, 25):
        x, y, seconds = walk[i]
        walk[i] = (x + 100, y, seconds)

    answer = upload(walk)

    assert answer["route_id"] == trail.id
    assert answer["activity"]["distance"] == pytest.approx(2000, rel=0.01)
    assert answer["activity"]["moving_time"] == pytest.approx(2000 / WALK, rel=0.01)


def test_a_point_every_second_does_not_add_distance():
    """GPS wanders by a metre or so, which added up to twice the distance."""
    noise = np.random.default_rng(1).normal(0, 0.7, (1700, 2))
    walk = [(dx, i * WALK + dy, float(i)) for i, (dx, dy) in enumerate(noise)]
    track = parse_gpx(gpx(walk))

    assert track.distance_m == pytest.approx(1700 * WALK, rel=0.06)
    assert track.moving_time_s == pytest.approx(1700, rel=0.02)
    # The line is what the distance on a trail is measured from
    assert geodesic_length(track.line.coords) == pytest.approx(
        track.distance_m, rel=0.03
    )
    assert len(track.times) == len(track.line.coords)


def test_a_track_without_times_stays_as_it_is():
    """Only its exact line tells whether it was uploaded before."""
    body = "".join(f'<trkpt lat="{5 + i * M}" lon="5"/>' for i in range(500))
    data = f'<gpx version="1.1"><trk><trkseg>{body}</trkseg></trk></gpx>'.encode()
    assert parse_gpx(data).distance_m == pytest.approx(499, rel=0.01)


def test_strava_times_are_kept(session, me):
    points = timed([(0, 0), (0, 300), (300, 300)])
    latlng = [[lat, lon] for lon, lat in degrees(p[:2] for p in points)]
    stream = {
        "latlng": {"data": latlng},
        "time": {"data": [round(p[2]) for p in points]},
    }
    strava.add_activity(session, me.id, {}, 7, strava.read_stream(stream))
    hike = session.exec(select(Activity)).one()
    assert hike.track_times == [0, 250, 500]
