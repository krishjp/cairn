"""Hikes along a trail and then off it to a peak, viewpoint or waterfall."""

import pytest
from geoalchemy2.shape import from_shape, to_shape
from shapely.geometry import LineString, box
from sqlmodel import select

from app.models.models import CanonicalRoute, TrailPoint
from app.services import osm_files, place_hikes
from app.services.osm_files import _Way
from app.services.place_hikes import (
    Goal,
    Trail,
    find_hikes,
    find_starts,
    walk_steps,
)
from app.services.place_trails import _Paths
from app.services.trail_line import geodesic_length

# 2.2 km north
TRAIL = [(6.0, 50.0), (6.0, 50.01), (6.0, 50.02)]
# From the trail's middle to a top 200 m east of it
SPUR = [(6.0, 50.01), (6.0014, 50.01), (6.0028, 50.01)]
TOP = Goal("West Top", "peak", SPUR[-1])
RIDGE = Trail(1, "Ridge Trail", TRAIL)


def paths(*lines):
    return _Paths(
        {
            "id": n,
            "tags": {"highway": "path"},
            "geometry": [{"lon": x, "lat": y} for x, y in line],
        }
        for n, line in enumerate(lines, 901)
    )


def at(*points):
    """Starts beside a road."""
    return {n: 0.0 for n in points}


def found(goal=TOP, trails=(RIDGE,), starts=None, lines=(SPUR,)):
    starts = {1: at(0)} if starts is None else starts
    return find_hikes([goal], paths(*lines), list(trails), starts)


def test_along_the_trail_and_then_off_it():
    (hike,) = found()
    assert hike.name == "West Top via Ridge Trail"
    assert hike.points == [*TRAIL[:2], *SPUR[1:]]
    assert hike.base_m == pytest.approx(geodesic_length(TRAIL[:2]))


def test_it_sets_out_from_the_nearest_road_before_there():
    (hike,) = found(starts={1: at(0, 2)})
    assert hike.points[0] in (TRAIL[0], TRAIL[2])
    # From the far end only: the other way along the trail
    (hike,) = found(starts={1: at(2)})
    assert hike.points == [TRAIL[2], TRAIL[1], *SPUR[1:]]
    assert hike.from_m > hike.to_m


def test_a_place_on_the_way_gets_no_hike():
    near = [(6.0, 50.01), (6.001, 50.01)]  # 70 m
    assert found(Goal("Rock", "viewpoint", near[-1]), lines=(near,)) == []


@pytest.mark.parametrize(
    "goal,trails,starts",
    [
        (TOP, (RIDGE,), {}),  # Nobody can set out on the trail
        # A trail passes it
        (TOP, (RIDGE, Trail(2, "Top Road", [(6.0028, 50.0), (6.0028, 50.02)])), None),
        # There is a hike to it
        (TOP, (RIDGE, Trail(2, "Top Path", SPUR)), {1: at(0), 2: at(0)}),
        # The trail is named after it, though it stops short
        (TOP, (Trail(1, "West Top Trail", TRAIL),), None),
    ],
)
def test_no_hike(goal, trails, starts):
    assert found(goal, trails, starts) == []


def test_a_short_trail_to_it_from_the_hills_is_not_a_hike_to_it():
    (hike,) = found(trails=(RIDGE, Trail(2, "Top Path", SPUR)))
    assert hike.base.id == 1


def test_one_nobody_can_set_out_on_is_walked_past():
    # Between the road trail and the top, a short one from deep in the hills
    stub = Trail(2, "Saddle Path", [(6.0014, 50.01), (6.0014, 50.012)])
    (hike,) = found(trails=(RIDGE, stub))
    assert hike.base.id == 1
    assert hike.points == [*TRAIL[:2], *SPUR[1:]]


def test_where_hikes_can_set_out():
    road = LineString([(5.999, 50.02), (6.001, 50.02)])
    assert find_starts([RIDGE], [road], [], walk_steps([])) == ({1: {2: 0.0}}, {})
    # Parking as near, with no way to walk from it
    assert find_starts([RIDGE], [], [(6.0, 49.997)], walk_steps([])) == ({}, {})
    # A walk of 2 km at most
    assert find_starts(
        [RIDGE], [], [(6.0, 49.98)], walk_steps([[(6.0, 49.98), TRAIL[0]]])
    ) == (
        {},
        {},
    )


def test_the_walk_from_parking_counts_in_the_hike():
    car = (6.0, 49.991)  # 1 km down a closed road from the trail
    starts, came = find_starts([RIDGE], [], [car], walk_steps([[car, TRAIL[0]]]))
    assert starts[1][0] == pytest.approx(1000, abs=5)
    (hike,) = find_hikes([TOP], paths(SPUR), [RIDGE], starts, came)
    assert hike.points == [car, *TRAIL[:2], *SPUR[1:]]
    assert hike.walk_in_m == pytest.approx(geodesic_length([car, TRAIL[0]]))


def test_a_walk_to_the_middle_of_a_trail():
    car = (5.995, 50.01)  # West of the trail, across from the spur
    starts, came = find_starts([RIDGE], [], [car], walk_steps([[car, TRAIL[1]]]))
    (hike,) = find_hikes([TOP], paths(SPUR), [RIDGE], starts, came)
    assert hike.points == [car, TRAIL[1], *SPUR[1:]]
    assert hike.base_m == 0


def test_each_other_way_up_is_a_hike_of_its_own():
    other_side = [(6.0056, 50.0), (6.0056, 50.01), (6.0056, 50.02)]
    east = Trail(2, "East Trail", other_side)
    from_east = [other_side[1], (6.0042, 50.01), SPUR[-1]]
    hikes = found(
        trails=(RIDGE, east), starts={1: at(0), 2: at(0)}, lines=(SPUR, from_east)
    )
    assert [h.name for h in hikes] == [
        "West Top via Ridge Trail",
        "West Top via East Trail",
    ]
    # The same ground from a second trail that shares it is one hike
    twin = Trail(3, "Twin Trail", TRAIL)
    assert len(found(trails=(RIDGE, twin), starts={1: at(0), 3: at(0)})) == 1


def test_round_a_loop_the_shorter_way():
    corners = [(6.0, 50.01), (6.02, 50.01), (6.02, 50.0), (6.0, 50.0)]
    loop = Trail(3, "Pond Loop", [*corners, corners[0]])
    spur = [corners[0], (6.0, 50.0114), (6.0, 50.0128)]
    # Set out two corners back, or one: the line's end is no wall
    (hike,) = found(Goal("Knob", "peak", spur[-1]), (loop,), {3: at(3)}, (spur,))
    assert hike.points == [corners[3], corners[0], *spur[1:]]
    assert hike.base_m == pytest.approx(geodesic_length([corners[3], corners[0]]))
    assert hike.along(hike.from_m) == 0


@pytest.fixture
def map_file(monkeypatch, tmp_path):
    (tmp_path / "here.poly").touch()
    (tmp_path / "here.osm.pbf").touch()
    monkeypatch.setattr(osm_files, "MAPS", tmp_path)
    monkeypatch.setattr(osm_files, "read_outline", lambda _: box(5, 49, 7, 51))
    monkeypatch.setattr(place_hikes, "_goals", lambda _: [TOP])
    monkeypatch.setattr(place_hikes, "find_bike_ins", lambda *_, **__: {})
    monkeypatch.setattr(osm_files, "parkings_of", lambda _: [TRAIL[0]])
    ways = [_Way(901, {"highway": "path"}, [], SPUR, LineString(SPUR))]
    monkeypatch.setattr(osm_files, "ways_within", lambda *_: ways)


def test_the_command_adds_it_once(session, map_file):
    base = CanonicalRoute(
        name="Ridge Trail",
        geometry=from_shape(LineString(TRAIL), srid=4326),
        length_m=geodesic_length(TRAIL),
        area="Far Forest",
    )
    session.add(base)
    session.commit()
    for name, distance in (("A Rock", 500), ("Far Rock", 2000)):
        session.add(
            TrailPoint(route_id=base.id, name=name, kind="peak", distance_m=distance)
        )
    session.commit()
    add = place_hikes.add_place_hikes
    assert add(session, area="Near Forest") == []
    assert len(add(session, dry_run=True)) == 1
    assert len(session.exec(select(CanonicalRoute)).all()) == 1
    assert len(add(session, area="Far Forest")) == 1
    (hike,) = session.exec(
        select(CanonicalRoute).where(CanonicalRoute.id != base.id)
    ).all()
    assert (hike.name, hike.area) == ("West Top via Ridge Trail", "Far Forest")
    assert hike.osm_id is None and hike.shape == "out_and_back"
    assert list(to_shape(hike.geometry).coords) == [*TRAIL[:2], *SPUR[1:]]
    points = session.exec(
        select(TrailPoint)
        .where(TrailPoint.route_id == hike.id)
        .order_by(TrailPoint.distance_m)
    ).all()
    # Only what is on the way there, and the place
    assert [p.name for p in points] == ["A Rock", "West Top"]
    assert points[-1].distance_m == pytest.approx(hike.length_m)
    assert add(session) == []
