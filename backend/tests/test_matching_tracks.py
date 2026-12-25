"""Matching recordings as phones and trackers really make them."""

from datetime import datetime, timedelta

import numpy as np
import pytest
from geoalchemy2.shape import to_shape
from sqlmodel import select

from app.models.models import Activity, CanonicalRoute, User
from app.services import strava
from app.services.gpx import parse_gpx
from app.services.matching import match_activity_to_route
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


# Switchbacks 100 m wide and 70 m apart, over 2 km long
ZIGZAG = [(100 * ((i + 1) // 2 % 2), 70 * (i // 2)) for i in range(28)]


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


def every(points, seconds):
    """What a tracker keeps that saves a position this often."""
    kept, due = [], 0.0
    for point in points:
        if point[2] >= due:
            kept.append(point)
            due = point[2] + seconds
    return kept if kept[-1] is points[-1] else [*kept, points[-1]]


def test_few_points_on_a_winding_trail(add, upload):
    """Straight lines between them cut the corners, but every point is on the trail."""
    trail = add("Zigzag", ZIGZAG)
    walk = line(*ZIGZAG, *ZIGZAG[-2::-1])

    assert upload(every(timed(walk), 180))["route_id"] == trail.id


def test_few_points_beside_a_trail_are_not_on_it(add, upload):
    add("Zigzag", ZIGZAG)
    road = line((-40, 0), (-40, 1000))

    answer = upload(every(timed(road), 180))
    assert (answer["route_id"], answer["suggestion"]) == (None, None)


def test_few_points_with_a_long_way_round_between_them(add, upload):
    """Both ends of a horseshoe were reached, but far too fast for the way round."""
    horseshoe = [(0, 0), (1500, 0), (1500, 60), (0, 60)]
    add("Horseshoe", horseshoe)
    straight = timed([(0, -1000), (0, 0), (0, 60), (0, 1000)])

    answer = upload(straight)
    assert (answer["route_id"], answer["suggestion"]) == (None, None)


@pytest.mark.parametrize("nearer", ["first", "second"])
def test_the_closer_of_two_paths_side_by_side(add, upload, nearer):
    """Points this far apart are near enough to both, so how near decides."""
    trails = {
        "first": add("Upper", [(0, 0), (0, 3000)]),
        "second": add("Lower", [(12, 0), (12, 3000)]),
    }
    x = 2 if nearer == "first" else 10
    walk = timed([(x, y) for y in range(0, 3001, 250)])

    assert upload(walk)["route_id"] == trails[nearer].id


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


def test_drive_home_is_offered_the_trail(client, session, add, upload):
    """The drive isn't hiked, but is left in the recording for the hiker to see."""
    trail = add("Valley", [(0, 0), (0, 3000)])
    walk = timed(line((0, 0), (0, 3000), (0, 0)))
    drive = timed(line((0, 0), (9000, 0), step=60), speed=15, start=walk[-1][2])

    answer = upload([*walk, *drive[1:]])

    assert answer["route_id"] is None
    assert answer["activity"]["distance"] == pytest.approx(15_000, rel=0.01)
    suggestion = answer["suggestion"]
    assert suggestion["trail"]["id"] == trail.id and suggestion["is_whole"]
    hike_id = answer["activity"]["id"]
    assert client.post(f"{API}/activities/{hike_id}/section").status_code == 200
    board = client.get(f"{API}/ranking/personal-leaderboard").json()["routes"]
    assert board[0]["distance_meters"] == pytest.approx(6000, rel=0.01)
    assert board[0]["moving_time"] == pytest.approx(6000 / WALK, rel=0.02)


def test_traffic_is_part_of_the_drive(add, upload):
    trail = add("Valley", [(0, 0), (0, 3000)])
    points = timed(line((0, 0), (0, 3000)))
    for start, end, speed in ((0, 5000, 15), (5000, 5400, 2), (5400, 12_000, 15)):
        points += timed(
            line((start, 3000), (end, 3000), step=50), speed, points[-1][2]
        )[1:]

    assert upload(points)["suggestion"]["trail"]["id"] == trail.id


def test_a_ride_is_not_all_a_drive(add, upload):
    """With nothing slower in it, there is no hike to tell apart."""
    trail = add("Rail Trail", [(0, 0), (0, 9000)])
    assert upload(timed(line((0, 0), (0, 9000)), speed=8))["route_id"] == trail.id


def test_gap_in_the_middle_does_not_hide_the_whole_trail(add, upload):
    """An eighth wasn't recorded, more than a hike may leave a trail for."""
    trail = add("Valley", [(0, 0), (0, 6000)])
    walk = timed(line((0, 0), (0, 6000)))
    kept = [p for p in walk if not 2600 < p[1] < 3400]

    assert upload(kept)["route_id"] == trail.id


def test_too_long_a_gap_offers_the_part_before_it(add, upload):
    add("Short", [(0, 0), (0, 1600)])
    walk = timed(line((0, 0), (0, 1600)))
    kept = [p for p in walk if not 900 < p[1] < 1380]

    answer = upload(kept)

    assert answer["route_id"] is None
    assert answer["suggestion"]["end_m"] == pytest.approx(900, abs=40)


def test_strava_times_show_gaps_and_drives(session, me, add):
    add("Valley", [(0, 0), (0, 3000)])
    walk = timed(line((0, 0), (0, 3000)))
    drive = timed(line((0, 3000), (9000, 3000), step=60), 15, walk[-1][2])
    points = [*walk, *drive[1:]]
    stream = {
        "latlng": {"data": [[lat, lon] for lon, lat in degrees(p[:2] for p in points)]},
        "time": {"data": [round(p[2]) for p in points]},
    }
    new_id = strava.add_activity(session, me.id, {}, 7, strava.read_stream(stream))

    assert match_activity_to_route(new_id, session=session) is None
    hike = session.exec(select(Activity)).one()
    assert len(hike.track_times) == len(to_shape(hike.raw_polyline).coords)

    # Without times it is the line and nothing else, as it was before
    del stream["time"]
    track = strava.read_stream(stream)
    assert (track.times, track.breaks) == (None, [])
    assert strava.read_stream({"latlng": {"data": [[5, 5]]}}) is None
    assert strava.read_stream({"latlng": {"data": [[5, 5], [5, 5]]}}) is None
    assert strava.read_stream({}) is None
