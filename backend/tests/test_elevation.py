"""The climb of trails and sections, with the USGS service faked."""

import json

import pytest
import requests
from geoalchemy2.shape import from_shape
from shapely.geometry import LineString
from sqlmodel import select

from app import add_elevation as command
from app.models.models import CanonicalRoute, TrailElevation, User
from app.services import elevation
from app.services.sections import get_or_create_section
from app.services.trail_line import TrailLine

API = "/api/v1"
SOUTH, NORTH = 40.0, 40.05  # About 5.5 km


class Usgs:
    """Answers like the real one: out of order, and without points it has nothing for."""

    def __init__(self):
        self.height = lambda lon, lat: 1000 + (lat - SOUTH) * 10_000
        self.failures = 0
        self.asked = []

    def post(self, url, data, headers, timeout):
        response = requests.Response()
        points = json.loads(data["geometry"])["points"]
        self.asked.append(len(points))
        response.status_code = 502 if self.failures else 200
        self.failures = max(0, self.failures - 1)
        heights = [self.height(*point) for point in points]
        samples = [
            {"locationId": i, "value": str(h)}
            for i, h in enumerate(heights)
            if h is not None
        ]
        answer = {"samples": samples[::-1]} if samples else {"error": {"code": 400}}
        response._content = json.dumps(answer).encode()
        return response


@pytest.fixture(autouse=True)
def usgs(monkeypatch):
    fake = Usgs()
    monkeypatch.setattr(elevation.requests, "post", fake.post)
    monkeypatch.setattr(elevation.time, "sleep", lambda _: None)
    return fake


@pytest.fixture
def trail(session):
    session.add(User(display_name="Ana", username="ana"))
    return add_trail(session)


def add_trail(session, lon=-100.0, name="Climb Test Trail"):
    line = LineString([(lon, SOUTH), (lon, NORTH)])
    route = CanonicalRoute(name=name, geometry=from_shape(line, srid=4326))
    session.add(route)
    session.flush()
    return route


def run(session, monkeypatch, *trails):
    """The command, for these trails only: the database may hold others."""
    ids = {t.id for t in trails}
    todo = command.trails_to_do
    with monkeypatch.context() as patch:
        patch.setattr(
            command, "trails_to_do", lambda s: [i for i in todo(s) if i in ids]
        )
        # The test's transaction has to stay open
        patch.setattr(session, "commit", session.flush)
        return command.add_elevation(session)


def shown(client, route):
    return client.get(f"{API}/ranking/route/{route.id}").json()["elevation"]


def test_small_bumps_are_not_climbing():
    assert elevation.climb([100, 101, 99.5, 101.5, 100]) == (0, 0)
    assert elevation.climb([100, 110, 105, 120, 119]) == (25, 5)


def test_a_steady_climb_that_never_jumps_counts_in_full():
    up, down = elevation.climb([100 + i * 0.5 for i in range(201)])
    assert up == pytest.approx(100, abs=2) and down == 0


def test_a_trail_shows_its_climb(client, session, trail, monkeypatch):
    assert shown(client, trail) is None
    assert run(session, monkeypatch, trail)
    found = shown(client, trail)
    assert set(found) == {"up_m", "down_m", "low_m", "high_m"}
    assert found["up_m"] == pytest.approx(500, abs=10)
    assert found["down_m"] == 0
    assert found["low_m"] == pytest.approx(1000, abs=5)
    assert found["high_m"] == pytest.approx(1500, abs=5)


def test_a_section_uses_its_trails_heights(client, session, trail, usgs, monkeypatch):
    middle = (SOUTH + NORTH) / 2
    # Up 250 m to the middle, then down again
    usgs.height = lambda lon, lat: 1250 - abs(lat - middle) * 10_000
    run(session, monkeypatch, trail)
    asked = len(usgs.asked)
    length = TrailLine.of(trail.geometry).length
    first, _ = get_or_create_section(trail.id, 0, length / 2, None, session)
    last, _ = get_or_create_section(
        trail.id, length * 0.75, length * 0.98, None, session
    )
    assert shown(client, first)["up_m"] == pytest.approx(250, abs=10)
    assert shown(client, first)["down_m"] == pytest.approx(0, abs=3)
    assert shown(client, last)["up_m"] == 0
    assert shown(client, last)["down_m"] == pytest.approx(115, abs=5)
    assert len(usgs.asked) == asked
    assert first.id not in command.trails_to_do(session)


@pytest.mark.parametrize("is_mapped_from_the_loop", [False, True])
def test_a_path_to_a_loop_counts_the_loop_once(
    client, session, trail, monkeypatch, is_mapped_from_the_loop
):
    """Up 250 m to a loop that climbs another 100 m, then down the same path."""
    fork, top, side = SOUTH + 0.025, SOUTH + 0.035, -100.01
    points = [(-100.0, SOUTH), (-100.0, fork), (-100.0, top), (side, top)]
    points += [(side, fork), (-100.0, fork)]
    if is_mapped_from_the_loop:
        points.reverse()
    trail.geometry = from_shape(LineString(points), srid=4326)
    session.flush()
    session.refresh(trail)
    run(session, monkeypatch, trail)
    found = shown(client, trail)
    assert found["up_m"] + found["down_m"] == pytest.approx(450, abs=15)
    assert found["round_trip_up_m"] == pytest.approx(350, abs=15)


def test_a_changed_line_is_worked_out_again(client, session, trail, usgs, monkeypatch):
    run(session, monkeypatch, trail)
    length = TrailLine.of(trail.geometry).length
    section, _ = get_or_create_section(trail.id, 0, length / 2, None, session)
    assert trail.id not in command.trails_to_do(session)

    shorter = LineString([(-100, SOUTH), (-100, SOUTH + 0.03)])
    trail.geometry = from_shape(shorter, srid=4326)
    session.flush()
    session.expire_all()
    # The old climb isn't shown for the new line
    assert shown(client, trail) is None and shown(client, section) is None
    run(session, monkeypatch, trail)
    assert shown(client, trail)["up_m"] == pytest.approx(300, abs=10)


def test_missing_heights_store_nothing(session, trail, usgs, monkeypatch):
    abroad = add_trail(session, lon=6.0)
    usgs.height = lambda lon, lat: None if lon > 0 or lat > 40.04 else 1000
    assert run(session, monkeypatch, trail, abroad)
    kept = select(TrailElevation).where(
        TrailElevation.route_id.in_([trail.id, abroad.id])
    )
    assert not session.exec(kept).all()


def test_a_long_trail_takes_several_requests(usgs):
    line = TrailLine([(-100, 40), (-100, 40.2)])
    heights = elevation.fetch_heights(line)
    assert usgs.asked == [500, len(heights) - 500]
    assert heights == sorted(heights)
    assert len(heights) == int(line.length // elevation.STEP_M) + 2


def test_a_busy_service_is_asked_again(client, session, trail, usgs, monkeypatch):
    usgs.failures = 2
    assert run(session, monkeypatch, trail)
    assert shown(client, trail)["up_m"] > 0


def test_a_service_that_is_down_stops_the_command(session, trail, usgs, monkeypatch):
    trails = [trail, *(add_trail(session, lon=-101 - i) for i in range(4))]
    usgs.failures = 10**6
    assert not run(session, monkeypatch, *trails)
    tries = len(elevation.RETRY_WAITS_S) + 1
    assert len(usgs.asked) == command.MAX_FAILURES * tries
    # Nothing is lost by it: they are still to do
    assert {t.id for t in trails} <= set(command.trails_to_do(session))


def test_a_trail_changed_meanwhile_is_left_for_next_time(
    session, trail, usgs, monkeypatch
):
    def height(lon, lat):
        trail.geometry = from_shape(LineString([(-100, 40), (-100, 41)]), srid=4326)
        session.flush()
        return 1000

    usgs.height = height
    monkeypatch.setattr(session, "rollback", lambda: None)
    run(session, monkeypatch, trail)
    assert session.get(TrailElevation, trail.id) is None


def test_a_chart_profile_runs_from_one_end_to_the_other(session):
    route = CanonicalRoute(
        name="Profile Ridge",
        geometry=from_shape(LineString([(-119, 37), (-118.99, 37)]), srid=4326),
    )
    session.add(route)
    session.flush()
    assert elevation.elevation_profile(route, None, session) is None
    line = TrailLine.of(route.geometry)
    heights = [1000 + 10 * i for i in range(int(line.length // elevation.STEP_M) + 2)]
    session.add(
        TrailElevation(route_id=route.id, **elevation.elevation_from(line, heights))
    )
    session.flush()
    profile, at = elevation.elevation_profile(route, None, session)
    assert len(profile) == len(at) == elevation.CHART_POINTS
    assert at[0] == 0 and at[-1] == pytest.approx(line.length, abs=0.1)
    assert profile == sorted(profile) and profile[-1] > profile[0]


def test_a_path_to_a_loop_is_charted_as_it_is_walked(session):
    # East along the path, round a square, and ending where the square began
    corners = [(-119, 37), (-118.99, 37), (-118.98, 37), (-118.98, 37.01),
               (-118.99, 37.01), (-118.99, 37)]  # fmt: skip
    route = CanonicalRoute(
        name="Lollipop", geometry=from_shape(LineString(corners), srid=4326)
    )
    session.add(route)
    session.flush()
    line = TrailLine.of(route.geometry)
    path, _ = line.inner_loop
    # Climbs along the path, and is level round the loop
    steps = int(line.length // elevation.STEP_M) + 2
    heights = [100 + min(i * elevation.STEP_M, path) / 10 for i in range(steps)]
    session.add(
        TrailElevation(route_id=route.id, **elevation.elevation_from(line, heights))
    )
    session.flush()
    profile, at = elevation.elevation_profile(route, None, session)
    assert at[0] == at[-1] == 0 and max(at) == pytest.approx(line.length, abs=30)
    assert profile[0] == pytest.approx(100, abs=3)
    assert profile[-1] == pytest.approx(profile[0], abs=0.2)
    assert profile[len(profile) // 2] == pytest.approx(100 + path / 10, abs=3)


def test_a_long_path_with_a_loop_is_charted_one_way(session):
    # 20 km, round a square, and the app shows it one way
    corners = [(-119, 37), (-118.78, 37), (-118.77, 37), (-118.77, 37.01),
               (-118.78, 37.01), (-118.78, 37)]  # fmt: skip
    route = CanonicalRoute(
        name="Long", geometry=from_shape(LineString(corners), srid=4326)
    )
    session.add(route)
    session.flush()
    line = TrailLine.of(route.geometry)
    heights = [100.0] * (int(line.length // elevation.STEP_M) + 2)
    session.add(
        TrailElevation(route_id=route.id, **elevation.elevation_from(line, heights))
    )
    session.flush()
    _, at = elevation.elevation_profile(route, None, session)
    assert at[0] == 0 and at[-1] == pytest.approx(line.length, abs=0.1)
