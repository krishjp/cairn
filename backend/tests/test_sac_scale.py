"""How hard the map says a trail is. Storm King's end is harder than its start."""

import osmium
import pytest
from geoalchemy2.shape import from_shape
from shapely.geometry import LineString, box

from app.models.models import CanonicalRoute, OfficialTrail, TrailApproach
from app.services.osm import import_trails
from app.services.sac_scale import Graded, add_grades, grades_of, read_ways

START = [(-123.79, 48.05), (-123.78, 48.05), (-123.77, 48.05)]
END = [(-123.77, 48.05), (-123.76, 48.05)]
SPUR = [(-123.78, 48.05), (-123.78, 48.06)]
WHOLE = [*START, END[1]]


def member(line, id, **tags):
    points = [{"lon": lon, "lat": lat} for lon, lat in line]
    return {"type": "way", "ref": id, "role": "", "tags": tags, "geometry": points}


def storm_king():
    return {
        "type": "relation",
        "id": 77,
        "tags": {"name": "Mount Storm King Trail", "route": "hiking"},
        "members": [
            member(START, 1, highway="path", sac_scale="demanding_mountain_hiking"),
            # Walked the other way on the map
            member(END[::-1], 2, highway="path", sac_scale="alpine_hiking"),
        ],
    }


def test_each_grade_has_its_length():
    found = grades_of(storm_king(), WHOLE)
    assert list(found) == ["demanding_mountain_hiking", "alpine_hiking"]
    easier, harder = found.values()
    assert easier == pytest.approx(2 * harder, rel=0.01) and harder > 700


def test_only_what_is_on_its_line_counts():
    element = storm_king()
    element["members"].append(member(SPUR, 3, sac_scale="difficult_alpine_hiking"))
    element["members"][1]["tags"]["sac_scale"] = "T4?"  # Not one of the scale
    assert list(grades_of(element, WHOLE)) == ["demanding_mountain_hiking"]
    del element["members"][0]["tags"]["sac_scale"]
    assert grades_of(element, WHOLE) == {}


def test_a_line_that_stops_between_two_points_has_that_part():
    half = [*START, (-123.765, 48.05)]
    found = grades_of(storm_king(), half)
    whole = grades_of(storm_king(), WHOLE)
    assert found["alpine_hiking"] == pytest.approx(whole["alpine_hiking"] / 2, abs=1)
    away = [*START, (-123.765, 48.051)]
    assert list(grades_of(storm_king(), away)) == ["demanding_mountain_hiking"]


def test_the_way_to_a_trail_does_not_get_its_grade():
    points = [{"lon": lon, "lat": lat} for lon, lat in END]
    way = {"type": "way", "id": 5, "tags": {"sac_scale": "hiking"}, "geometry": points}
    assert grades_of(way, WHOLE) == grades_of(way, END) != {}


def test_an_import_stores_it(session):
    import_trails([storm_king()], [], session)
    route = session.query(CanonicalRoute).filter_by(osm_id=77).one()
    assert list(route.sac_scale) == ["demanding_mountain_hiking", "alpine_hiking"]


def test_those_we_have_get_it_from_a_map_file(session, tmp_path):
    map_file = tmp_path / "test.osm.pbf"
    with osmium.SimpleWriter(str(map_file)) as writer:
        for id, place in enumerate(WHOLE, 1):
            writer.add_node(osmium.osm.mutable.Node(id=id, location=place))
        for id, nodes, tags in (
            (1, [1, 2, 3], {"highway": "path", "sac_scale": "hiking"}),
            (2, [3, 4], {"highway": "path"}),
        ):
            writer.add_way(osmium.osm.mutable.Way(id=id, nodes=nodes, tags=tags))
    route, other = (
        CanonicalRoute(name=name, geometry=from_shape(LineString(line), srid=4326))
        for name, line in (("Full hike", WHOLE[::-1]), ("Elsewhere", SPUR))
    )
    session.add_all([route, other])
    session.flush()
    graded = Graded(read_ways(map_file))
    area = box(-124, 48, -123, 49)
    assert add_grades(session, graded, area, dry_run=True)["hiking"] == 1
    session.refresh(route)
    assert route.sac_scale is None
    far = CanonicalRoute(
        name="No map",
        geometry=from_shape(LineString([(0, 0), (0, 1)]), srid=4326),
        sac_scale={"hiking": 1.0},
    )
    session.add(far)
    session.flush()
    add_grades(session, graded, area)
    session.refresh(far)
    assert far.sac_scale == {"hiking": 1.0}
    session.refresh(route)
    session.refresh(other)
    assert route.sac_scale == {"hiking": pytest.approx(1491, abs=5)}
    assert other.sac_scale == {}


def test_what_was_added_to_a_trail_is_left_out_as_in_imports(session):
    way = [(-123.80, 48.05), START[0]]
    graded = Graded([(way, "alpine_hiking"), (START, "hiking"), (END, "hiking")])
    area = box(-124, 48, -123, 49)

    def add(osm_id, **fields):
        line = from_shape(LineString([way[0], *WHOLE]), srid=4326)
        route = CanonicalRoute(name="Peak", osm_id=osm_id, geometry=line, **fields)
        session.add(route)
        session.flush()
        ways = [{"line": way}]
        session.add(
            TrailApproach(
                route_id=route.id, status="joined", ways=ways, missing_share=0
            )
        )
        session.flush()
        return route.id

    mapped, full_hike, official = add(5), add(None), add(6, sac_scale={"hiking": 1.0})
    session.add(
        OfficialTrail(
            route_id=official,
            status="used",
            line=WHOLE,
            name="Peak",
            source="NPS",
            length_m=1.0,
        )
    )
    session.flush()
    add_grades(session, graded, area)
    found = {
        id: session.get(CanonicalRoute, id, populate_existing=True).sac_scale
        for id in (mapped, full_hike, official)
    }
    assert list(found[mapped]) == ["hiking"]
    assert list(found[full_hike]) == ["hiking", "alpine_hiking"]
    assert found[official] == {"hiking": 1.0}
    # What an import found for a line with more on it is better than this
    route = session.get(CanonicalRoute, mapped)
    route.sac_scale = {"mountain_hiking": 5.0}
    session.flush()
    add_grades(session, graded, area)
    session.refresh(route)
    assert route.sac_scale == {"mountain_hiking": 5.0}
