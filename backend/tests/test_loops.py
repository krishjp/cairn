"""Loops with a gap on the map, and trails that are out of use."""

import pytest
from geoalchemy2.shape import from_shape, to_shape
from shapely.geometry import LineString

from app import inactive_trails
from app.models.models import CanonicalRoute, TrailApproach
from app.services import loops, osm
from app.services.approaches import with_way_back
from app.services.osm_files import _Way
from app.services.trail_line import TrailLine
from app.services.trail_rules import is_inactive, is_inactive_name

API = "/api/v1"
# Three sides of a square, about 850 by 1,100 m
OPEN = [(-100.0, 40.0), (-100.0, 40.01), (-99.99, 40.01), (-99.99, 40.0)]


def way(id, coords, nodes, **tags):
    tags = {"highway": "path", **tags}
    return _Way(id, tags, nodes, coords, LineString(coords))


TRAIL = way(1, OPEN, [1, 2, 3, 4], name="Pond Loop")
GAP = way(2, [OPEN[3], (-99.995, 40.0), OPEN[0]], [4, 5, 1], name="Creek Trail")


def reason(*ways):
    return loops.find_way_back(LineString(OPEN), [TRAIL, *ways])


def test_the_gap_is_found():
    back, _ = reason(GAP)
    assert back.along == ["Creek Trail"]
    assert 800 < back.length_m < 900
    whole = with_way_back(LineString(OPEN), back.points)
    assert TrailLine.of(whole).shape == "loop"
    assert list(whole.coords)[:4] == OPEN  # Places along it stay where they are


def test_a_side_path_right_at_the_end_is_used():
    """Its first metres are beside the trail, but aren't the trail."""
    near = [OPEN[3], (-99.99001, 39.99998), (-99.995, 40.0), OPEN[0]]
    assert reason(way(2, near, [4, 6, 5, 1]))[0]


@pytest.mark.parametrize(
    "ways,why",
    [
        ([], "no short way back"),
        # Round by the south, longer than half of the trail
        (
            [way(2, [OPEN[3], (-99.99, 39.99), (-100, 39.99), OPEN[0]], [4, 7, 8, 1])],
            "no short way back",
        ),
        (
            [way(2, [OPEN[3], OPEN[0]], [4, 1], highway="secondary")],
            "the way back is on a road",
        ),
        (
            [
                way(
                    2,
                    [OPEN[3], (-99.996, 40.0), (-100.001, 40.001), OPEN[0]],
                    [4, 5, 6, 1],
                )
            ],
            "the way back crosses the trail",
        ),
        (
            [GAP, way(3, [OPEN[3], (-99.995, 39.999), OPEN[0]], [4, 9, 1])],
            "more than one way back",
        ),
    ],
)
def test_no_guesses(ways, why):
    assert reason(*ways) == (None, why)


def test_a_shorter_way_that_shares_more_is_found():
    """Though a longer one shares nothing, which the search likes better."""
    fork, bend = (-99.993, 40.0), (-99.9965, 39.9987)
    straight = way(2, [OPEN[3], fork, OPEN[0]], [4, 5, 1])
    shares = way(3, [fork, bend, OPEN[0]], [5, 6, 1])
    apart = way(4, [OPEN[3], (-99.995, 39.9965), OPEN[0]], [4, 7, 1])
    assert reason(straight, shares) == (None, "more than one way back")
    assert reason(straight, apart)[0]
    assert reason(straight, shares, apart) == (None, "more than one way back")


def test_a_service_road_for_cars_is_a_road():
    road = {"highway": "service", "motor_vehicle": "yes"}
    back = way(2, [OPEN[3], OPEN[0]], [4, 1], **road)
    assert reason(back) == (None, "the way back is on a road")
    assert reason(way(2, back.coords, back.nodes, highway="service"))[0]


def test_an_open_lollipop_is_still_closed():
    line = LineString([*OPEN, (-99.989, 40.001), (-99.988, 40.0), OPEN[-1]])
    assert TrailLine.of(line).shape == "lollipop"
    back, _ = reason(GAP)
    whole = with_way_back(line, back.points)
    assert whole.coords[0] == whole.coords[-1]
    assert with_way_back(whole, back.points) == whole  # Only once


def test_a_gated_road_is_a_path():
    gate = way(2, [OPEN[3], OPEN[0]], [4, 1], highway="tertiary", motor_vehicle="no")
    assert reason(gate)[0]


@pytest.fixture
def pond(session, monkeypatch):
    route = CanonicalRoute(
        name="Pond Loop", geometry=from_shape(LineString(OPEN), 4326), osm_id=-1
    )
    session.add(route)
    session.flush()
    ways = [TRAIL, GAP]
    monkeypatch.setattr(loops, "find_map", lambda bbox: "map")
    monkeypatch.setattr(loops, "ways_within", lambda *_: ways)
    return route, ways


def test_a_loop_is_closed(session, pond):
    route, _ = pond
    assert loops.close_loops(session, dry_run=True)[0].way
    assert route.shape == "out_and_back"
    loops.close_loops(session)
    session.refresh(route)
    assert route.shape == "loop"
    assert route.length_m == pytest.approx(TrailLine.of(route.geometry).length)
    assert not loops.close_loops(session)  # Only once


def test_a_loop_turned_round_meanwhile_is_left_alone(session, pond, monkeypatch):
    route, ways = pond
    turned = from_shape(LineString(OPEN[::-1]), 4326)

    def turn_and_read(*_):
        route.geometry = turned
        session.flush()
        return ways

    monkeypatch.setattr(loops, "ways_within", turn_and_read)
    loops.close_loops(session)
    session.refresh(route)
    assert list(to_shape(route.geometry).coords) == OPEN[::-1]


def test_an_unreadable_map_file_is_told(session, pond, monkeypatch):
    def unreadable(*_):
        raise loops.MapFileError("broken")

    monkeypatch.setattr(loops, "ways_within", unreadable)
    assert loops.close_loops(session)[0].why_not == loops.UNREAD


def test_an_inactive_path_is_not_the_way_back(session, pond):
    _, ways = pond
    ways[1] = way(2, GAP.coords, GAP.nodes, disused="yes")
    assert loops.close_loops(session)[0].why_not == "no short way back"


def test_no_second_trail_for_the_same_hike(session, pond):
    whole = LineString([*OPEN, OPEN[0]])
    session.add(CanonicalRoute(name="Pond", geometry=from_shape(whole, 4326)))
    session.flush()
    assert loops.close_loops(session)[0].why_not == "we have that loop already"


@pytest.mark.parametrize(
    "name", ["Peak Trail via Pond Loop", "Pond Loop Spur", "Pond Loop Road"]
)
def test_other_trails_are_left_alone(session, pond, name):
    route, _ = pond
    route.name = name
    session.flush()
    assert not loops.close_loops(session)


def test_one_with_another_start_is_left_alone(session, pond):
    session.add(TrailApproach(route_id=pond[0].id, ways=[], missing_share=0.5))
    session.flush()
    assert not loops.close_loops(session)


def element(coords, **tags):
    geometry = [{"lon": lon, "lat": lat} for lon, lat in coords]
    member = {"type": "way", "ref": 1, "role": "", "tags": tags, "geometry": geometry}
    tags = {"name": "Pond Loop", **tags}
    return {"type": "relation", "id": -1, "tags": tags, "members": [member]}


@pytest.mark.parametrize("coords", [OPEN, OPEN[::-1]])
def test_an_import_keeps_it_closed(session, pond, coords):
    route, _ = pond
    loops.close_loops(session)
    length = route.length_m
    osm.import_trails([element(coords)], None, session)
    session.refresh(route)
    assert route.shape == "loop"
    assert route.length_m == pytest.approx(length)


def test_an_import_of_a_moved_gap_keeps_the_old_line(session, pond):
    route, _ = pond
    loops.close_loops(session)
    before = to_shape(route.geometry)
    osm.import_trails([element(OPEN[:3], disused="yes")], None, session)
    session.refresh(route)
    assert to_shape(route.geometry).equals(before)
    assert route.is_inactive  # All the same


@pytest.mark.parametrize(
    "name,hidden",
    [
        ("Mill Creek Trail (abandoned)", True),
        ("UNMAINTAINED", True),
        ("Sentier ABANDONNÉ", True),
        ("Rob Brook Trail (Closed)", True),
        ("Cross Town Trail -abandoned segment-", True),
        ("Klondike Notch Trail - Closed Section", True),
        ("Back Door (Closed December 1 - June 15)", False),
        ("Church Pond Loop Trail (Section Closed)", False),
        ("Reckless Abandon", False),
        ("Mineral Canyon Road (Closed)", False),
        ("Abandoned Pool Trail", False),
        ("Ridge Trail via Old Road (Abandoned)", False),
    ],
)
def test_names_of_inactive_trails(name, hidden):
    assert is_inactive_name(name) == hidden


def names(client, query):
    found = client.get(f"{API}/routes/search", params={"q": query}).json()
    return [route["name"] for route in found]


def test_an_inactive_trail_is_hidden_but_kept(client, session):
    line = from_shape(LineString(OPEN), 4326)
    route = CanonicalRoute(name="Quarry Trail (Closed)", geometry=line)
    session.add(route)
    session.flush()
    section = CanonicalRoute(
        name="Quarry Steps", geometry=line, parent_id=route.id, start_m=0, end_m=900
    )
    session.add(section)
    session.flush()
    assert len(names(client, "quarry")) == 2
    steps = f"{API}/routes/{route.id}/sections"
    assert len(client.get(steps).json()["sections"]) == 1
    section.is_inactive = True
    session.flush()
    assert client.get(steps).json()["sections"] == []
    section.is_inactive = None
    session.flush()
    assert inactive_trails.hide_by_name(session) == [route]
    assert names(client, "quarry") == []
    assert session.get(CanonicalRoute, route.id)
    # Shown by somebody, which neither a name nor an import changes
    route.is_inactive = False
    session.flush()
    assert inactive_trails.hide_by_name(session) == []
    assert len(names(client, "quarry")) == 2


@pytest.mark.parametrize("before,after", [(None, True), (True, True), (False, False)])
def test_an_import_hides_disused_trails(session, before, after):
    route = CanonicalRoute(
        name="Pond Loop",
        geometry=from_shape(LineString(OPEN), 4326),
        osm_id=-1,
        is_inactive=before,
    )
    session.add(route)
    session.flush()
    osm.import_trails([element(OPEN, disused="yes")], None, session)
    session.refresh(route)
    assert route.is_inactive is after


def test_a_hike_out_of_use_on_paths_in_use():
    hike = element(OPEN)
    hike["tags"]["abandoned"] = "yes"
    assert not is_inactive(hike)  # Put together here, with the tags of one way
    assert is_inactive({**hike, "id": 1})


def test_an_old_road_is_not_hidden():
    assert is_inactive(element(OPEN, disused="yes", highway="path"))
    assert not is_inactive(element(OPEN, disused="yes", highway="track"))


def test_an_import_never_shows_a_hidden_trail(session):
    route = CanonicalRoute(
        name="Pond Loop",
        geometry=from_shape(LineString(OPEN), 4326),
        osm_id=-1,
        is_inactive=True,
    )
    session.add(route)
    session.flush()
    osm.import_trails([element(OPEN)], None, session)
    session.refresh(route)
    assert route.is_inactive is True


def test_mapped_loops_near_ours(session, monkeypatch):
    near = [(lon + 0.012, lat) for lon, lat in [*OPEN, OPEN[0]]]
    far = [(lon + 1, lat) for lon, lat in near]
    routes = [
        {**element(near), "id": 7, "tags": {"name": "Lake Loop"}},
        {**element(far), "id": 8, "tags": {"name": "Far Loop"}},
        {**element(OPEN), "id": 9, "tags": {"name": "Not a Loop"}},
        {**element(near), "id": 10, "tags": {"name": "Coast Trail Stage 4"}},
    ]
    session.add(CanonicalRoute(name="A", geometry=from_shape(LineString(OPEN), 4326)))
    session.flush()
    monkeypatch.setattr(loops, "hiking_routes", lambda _: routes)
    assert [e["id"] for e in loops.mapped_loops(session, ["map"])] == [7]
