"""Trails start at the end that a road, parking or bus stop reaches."""

import pytest
from geoalchemy2.shape import from_shape, to_shape
from shapely.geometry import LineString
from sqlmodel import select

from app.models.models import (
    CanonicalRoute,
    OfficialTrail,
    TrailApproach,
    TrailElevation,
    TrailNotice,
    TrailPoint,
)
from app.services import osm
from app.services.approaches import PathNetwork
from app.services.elevation import elevation_from, elevation_of
from app.services.official import use_official
from app.services.sections import get_or_create_section, line_facts
from app.services.trail_line import TrailLine

# From a lake to a road 3.3 km south. 0.01 degrees of latitude is 1112 m.
DOWN = [(6.0, 50.03), (6.0, 50.02), (6.0, 50.01), (6.0, 50.0)]
UP = DOWN[::-1]
ROAD, LAKE = UP[0], UP[-1]


def way(line, id=901, name="Lake Trail"):
    geometry = [{"lon": lon, "lat": lat} for lon, lat in line]
    tags = {"name": name, "highway": "path"}
    return {"type": "way", "id": id, "tags": tags, "geometry": geometry}


def parking(at, id=11):
    tags = {"amenity": "parking"}
    return {"type": "node", "id": id, "lon": at[0], "lat": at[1], "tags": tags}


def lake_trail(session):
    query = select(CanonicalRoute).where(CanonicalRoute.osm_id == 901)
    return session.exec(query.execution_options(populate_existing=True)).one()


@pytest.fixture
def load(session):
    def load(line=DOWN, stops=(ROAD,), others=(), bbox=None, official=None):
        elements = [way(line), *others]
        access = [parking(at, id) for id, at in enumerate(stops, 11)]
        network = PathNetwork(elements, access, bbox) if stops else None
        osm.import_trails(elements, None, session, network, official)
        return lake_trail(session)

    return load


def coords(route):
    return list(to_shape(route.geometry).coords)


@pytest.mark.parametrize("line", [DOWN, UP])
def test_a_trail_starts_at_the_end_people_can_reach(load, line):
    for _ in range(2):
        assert coords(load(line)) == UP


@pytest.mark.parametrize(
    "stops",
    [
        (),
        (LAKE,),
        (ROAD, LAKE),
        ((6.0, 50.015),),  # In the middle
        ((6.5, 50.0),),
    ],
)
def test_it_keeps_its_direction_if_neither_or_both_or_the_start_is_reached(load, stops):
    assert coords(load(DOWN, stops)) == DOWN


def test_loops_keep_their_direction(load):
    loop = [LAKE, (6.02, 50.02), ROAD, (6.0, 50.02), LAKE]
    assert coords(load(loop)) == loop
    almost = [*loop[:-1], (6.0, 50.0299)]
    assert coords(load(almost)) == almost  # The road is in its middle


def test_a_short_walk_to_the_end_counts(load):
    # The road is 220 m from the end along another path, or 440 m
    near = way([ROAD, (6.0, 49.998)], 902, "Link")
    assert coords(load(stops=[(6.0, 49.998)], others=[near])) == UP


def test_a_long_walk_to_the_end_does_not_count(load):
    far = way([ROAD, (6.0, 49.996)], 902, "Link")
    assert coords(load(stops=[(6.0, 49.996)], others=[far])) == DOWN


def test_an_end_outside_the_imported_area_is_not_judged(load):
    # Nobody asked what is at the lake, which may have a road too
    assert coords(load(bbox="49.9,5.9,50.02,6.1")) == DOWN
    assert coords(load(bbox="49.9,5.9,50.1,6.1")) == UP


def add_section(route, start_m, end_m, session, name=None):
    section, _ = get_or_create_section(route.id, start_m, end_m, name, session)
    session.commit()
    return section


def test_turning_a_trail_keeps_everything_in_its_place(session, load):
    route = load(stops=())
    length = route.length_m
    for name, at in (("Falls", 1000.0), ("Bridge", 2000.0)):
        point = TrailPoint(route_id=route.id, name=name, kind="x", distance_m=at)
        session.add(point)
    line = TrailLine.of(route.geometry)
    heights = [2000 - 5.0 * i for i in range(len(range(0, int(length) + 1, 30)) + 1)]
    fields = elevation_from(line, heights)
    session.add(TrailElevation(route_id=route.id, **fields))
    session.commit()
    named = add_section(route, 1000, 2000, session)
    by_mile = add_section(route, 300, 900, session)
    own = add_section(route, 1500, 2900, session, "The pretty part")
    before = {s.id: coords(s) for s in (named, by_mile, own)}
    climbs = {s.id: elevation_of(s, route, session) for s in (named, by_mile, own)}
    assert (named.name, by_mile.name) == (
        "Falls to Bridge",
        "Lake Trail, mile 0.2 to 0.6",
    )

    for _ in range(2):
        route = load()
        assert coords(route) == UP
        assert route.length_m == pytest.approx(length)
        for section in (named, by_mile, own):
            session.refresh(section)
            now = [p for point in coords(section)[::-1] for p in point]
            then = [p for point in before[section.id] for p in point]
            assert now == pytest.approx(then, abs=1e-7)
            climb = elevation_of(section, route, session)
            assert climb["up_m"] == pytest.approx(climbs[section.id]["down_m"], abs=3)
            assert climb["high_m"] == pytest.approx(
                climbs[section.id]["high_m"], abs=0.5
            )
        assert named.start_m == pytest.approx(length - 2000, abs=0.1)
        assert named.name == "Bridge to Falls"
        assert by_mile.name == "Lake Trail, mile 1.5 to 1.9"
        assert own.name == "The pretty part"
        points = session.exec(select(TrailPoint)).all()
        assert {p.name: p.distance_m for p in points} == pytest.approx(
            {"Falls": length - 1000, "Bridge": length - 2000}
        )
        climb = elevation_of(route, None, session)
        assert (climb["up_m"], climb["down_m"]) == (fields["down_m"], fields["up_m"])


@pytest.mark.parametrize("where", ["section", "notice"])
def test_a_trail_with_mile_markers_in_words_is_not_turned(session, load, where):
    route = load(stops=())
    if where == "section":
        add_section(route, 1000, 2000, session, "Camp at mile 1.2")
    else:
        notice = {"kind": "caution", "text": "Washed out at mile 2.", "source_url": "x"}
        session.add(TrailNotice(route_id=route.id, checked_on="2026-12-01", **notice))
        session.commit()
    assert coords(load()) == DOWN


def test_a_trail_keeps_its_direction_when_it_is_drawn_the_other_way(load):
    assert coords(load()) == UP
    # Without knowing where the roads are, as when their server fails
    assert coords(load(DOWN, stops=())) == UP


def test_an_official_line_is_turned_with_its_trail(session, load):
    route = load(stops=())
    line = [[6.0001, lat] for _, lat in DOWN]
    row = OfficialTrail(
        route_id=route.id, name="Lake Trail", source="NPS", length_m=3337, line=line
    )
    session.add(row)
    session.commit()
    use_official(row.id, None, session)
    for _ in range(2):
        assert coords(load()) == [tuple(point) for point in line[::-1]]


def test_a_missing_official_trail_is_offered_from_the_road(session, load):
    creek = [(6.05, lat) for _, lat in DOWN]
    about = {"name": "Creek Trail", "sourceoriginator": "NPS"}
    shape = {"type": "LineString", "coordinates": creek}
    feature = {"type": "Feature", "properties": about, "geometry": shape}
    official = [feature], "49.9,5.9,50.1,6.1"
    for _ in range(2):
        path = way([creek[-1], (6.05, 49.999)], 902, "Link")
        load(others=[path], stops=[ROAD, (6.05, 49.999)], official=official)
        (row,) = session.exec(select(OfficialTrail)).all()
        assert tuple(row.line[0]) == creek[-1]


def test_a_joined_start_stays(session, load):
    way_there = [(6.02, 50.03), LAKE]
    route = load(stops=())
    whole = LineString([way_there[0], *DOWN])
    route.geometry = from_shape(whole, srid=4326)
    joined = {"start": "Pass", "via": None, "length_m": 1431.0}
    joined["line"] = [list(point) for point in way_there]
    approach = TrailApproach(
        route_id=route.id, status="joined", missing_share=0.4, ways=[joined]
    )
    session.add(approach)
    session.commit()
    for _ in range(2):
        assert coords(load()) == list(whole.coords)


# A loop around a lake, and the path from it to a road 220 m or 1112 m away
LOOP = [LAKE, (6.01, 50.035), (6.0, 50.04), (5.99, 50.035), LAKE]


@pytest.mark.parametrize("path", [[(6.0, 50.028)], [(6.0, 50.02)]])
@pytest.mark.parametrize("is_mapped_from_road", [True, False])
def test_a_path_to_a_loop_starts_at_the_road(session, load, path, is_mapped_from_road):
    line = [*LOOP, *path]
    route = load(line[::-1] if is_mapped_from_road else line, stops=())
    facts = line_facts(route)
    line_before = TrailLine.of(route.geometry)
    ats = [*range(0, int(line_before.length) + 1, 30), line_before.length]
    heights = [2000 + 20_000 * (line_before.point_at(at)[1] - 50) for at in ats]
    fields = elevation_from(line_before, heights)
    session.add(TrailElevation(route_id=route.id, **fields))
    session.commit()
    climb = elevation_of(route, None, session)["round_trip_up_m"]
    for _ in range(2):
        route = load(line, stops=path)
        assert coords(route) == line[::-1]
        assert facts["loop_m"] > 1000
        turned = line_facts(route)
        assert turned.pop("loop_start_m") > 200  # After the path to it
        assert turned == pytest.approx({key: facts[key] for key in turned})
        now = elevation_of(route, None, session)["round_trip_up_m"]
        assert now == pytest.approx(climb, rel=0.05)


def test_a_loop_by_the_road_keeps_its_short_spur_at_the_end(load):
    spur = [*LOOP, (6.0, 50.028)]
    assert coords(load(spur, stops=[LAKE])) == spur
