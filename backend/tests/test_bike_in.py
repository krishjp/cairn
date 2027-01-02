import pytest

from app.services import bike_in, osm_files
from app.services.osm_files import _Way

# A road to a gate, a closed track from it north, and a trail from the track's end
ROAD = ({"highway": "unclassified"}, [(5.99, 50.0), (6.0, 50.0)])
CLOSED = ({"highway": "track", "motor_vehicle": "no"}, [(6.0, 50.0), (6.0, 50.05)])
TRAIL = [(6.0, 50.05), (6.01, 50.06)]


@pytest.fixture
def ways(monkeypatch):
    found = [ROAD, CLOSED]
    monkeypatch.setattr(
        osm_files,
        "ways_within",
        lambda *_: [
            _Way(n, tags, [], coords, None) for n, (tags, coords) in enumerate(found)
        ],
    )
    monkeypatch.setattr(osm_files, "parkings_of", lambda _: [])
    return found


def test_the_ride_to_a_trail_past_a_gate(ways):
    ((ride, end),) = bike_in.find_bike_ins("map", {1: TRAIL}).values()
    assert (ride, end) == (pytest.approx(5566, abs=bike_in.REACH_M), 0)


def test_an_open_track_past_the_gate_is_still_ridden(ways):
    ways.append(({"highway": "track"}, [(6.0, 50.05), (6.0, 50.06)]))
    ((ride, _),) = bike_in.find_bike_ins(
        "map", {1: [(6.0, 50.06), (6.01, 50.07)]}
    ).values()
    assert ride == pytest.approx(6679, abs=bike_in.REACH_M)


def test_parking_behind_the_gate_is_no_way_round_it(ways, monkeypatch):
    monkeypatch.setattr(osm_files, "parkings_of", lambda _: [TRAIL[0]])
    assert list(bike_in.find_bike_ins("map", {1: TRAIL})) == [1]


def test_parking_away_from_any_track_is_by_a_road(ways, monkeypatch):
    monkeypatch.setattr(osm_files, "parkings_of", lambda _: [TRAIL[1]])
    assert bike_in.find_bike_ins("map", {1: TRAIL}) == {}


def test_no_ride_to_a_trail_a_car_gets_to(ways):
    ways.append(({"highway": "residential"}, [(6.009, 50.06), (6.02, 50.06)]))
    assert bike_in.find_bike_ins("map", {1: TRAIL}) == {}


@pytest.mark.parametrize(
    "tags",
    [
        {"highway": "track"},  # Can be driven
        {"highway": "track", "access": "private"},
        {"highway": "track", "motor_vehicle": "no", "bicycle": "no"},
    ],
)
def test_ways_with_no_ride_on_them(ways, tags):
    ways[1] = (tags, CLOSED[1])
    assert bike_in.find_bike_ins("map", {1: TRAIL}) == {}


def test_a_closed_road_that_bikes_are_let_by():
    assert bike_in.is_ridden(
        {"highway": "track", "access": "no", "bicycle": "designated"}
    )
