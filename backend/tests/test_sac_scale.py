"""How hard the map says a trail is. Storm King's end is harder than its start."""

import osmium
import pytest
from geoalchemy2.shape import from_shape
from shapely.geometry import LineString

from app.models.models import CanonicalRoute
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


def test_a_grade_of_the_whole_route_is_for_parts_without_one():
    element = storm_king()
    element["tags"]["sac_scale"] = "hiking"
    del element["members"][0]["tags"]["sac_scale"]
    assert list(grades_of(element, WHOLE)) == ["hiking", "alpine_hiking"]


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
    assert add_grades(session, graded, dry_run=True)["hiking"] == 1
    session.refresh(route)
    assert route.sac_scale is None
    add_grades(session, graded)
    session.refresh(route)
    session.refresh(other)
    assert route.sac_scale == {"hiking": pytest.approx(1491, abs=5)}
    assert other.sac_scale == {}
