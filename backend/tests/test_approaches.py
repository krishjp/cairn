"""Imported trails that start partway along another one, and an admin's answer."""

import time
from concurrent.futures import ThreadPoolExecutor

import pytest
from datetime import date
from geoalchemy2.shape import from_shape, to_shape
from shapely.geometry import LineString
from sqlalchemy import text
from sqlmodel import Session, delete, select

from app.api.deps import get_current_admin_user
from app.core.db import engine
from app.main import app
from app.models.models import (
    Activity,
    CanonicalRoute,
    SectionSuggestion,
    TrailApproach,
    TrailPoint,
    TrailNotice,
    User,
)
from app.services import osm
from app.services.approaches import (
    PathNetwork,
    add_full_hikes,
    join_way,
    keep_as_is,
    start_at,
)
from app.services.trail_line import TrailLine
from app.services.trail_names import have_same_name, name_via

API = "/api/v1"
# A trail 3.3 km north from a road, with a short one going on from its end. 0.01
# degrees of latitude is 1112 m.
VALLEY = [(6.0, 50.0), (6.0, 50.01), (6.0, 50.02), (6.0, 50.03)]
SUMMIT = [(6.0, 50.03), (6.0, 50.036)]
# Longer, but where people usually start
RIDGE = [(6.07, 50.03), (6.03, 50.03), (6.0, 50.03)]


def way(id, name, points):
    geometry = [{"lon": lon, "lat": lat} for lon, lat in points]
    tags = {"name": name, "highway": "path", "hiking": "yes"}
    return {"type": "way", "id": id, "tags": tags, "geometry": geometry}


def place(id, at, **tags):
    return {"type": "node", "id": id, "lon": at[0], "lat": at[1], "tags": tags}


def ways(summit=SUMMIT):
    return [
        way(901, "Valley Trail", VALLEY),
        way(902, "Summit Trail", summit),
        way(903, "Ridge Trail", RIDGE),
    ]


ROAD = {"type": "way", "id": 1, "tags": {"name": "Main Road"}, "nodes": [11]}
ACCESS = [
    place(11, VALLEY[0]),  # Where Main Road meets the path
    ROAD,
    place(12, (6.0702, 50.03), highway="bus_stop"),
    place(13, (6.0701, 50.0301), highway="trailhead", name="Ridge Trailhead"),
    # As at Angels Landing: called a trailhead, but only where two trails meet
    place(14, SUMMIT[0], highway="trailhead", name="Summit Trailhead"),
]


@pytest.fixture
def load(session):
    def load(elements=None, access=ACCESS):
        elements = elements or ways()
        network = PathNetwork(elements, access)
        osm.import_trails(elements, [], session, network)
        found = select(CanonicalRoute).where(CanonicalRoute.osm_id == 902)
        return session.exec(found.execution_options(populate_existing=True)).one()

    return load


def waiting(client):
    return client.get(f"{API}/admin/approaches").json()


def answer(client, route, action, **body):
    return client.post(f"{API}/admin/approaches/{route.id}/{action}", json=body)


def test_only_the_trail_nobody_can_start_on_is_asked_about(client, load):
    route = load()
    found = waiting(client)
    assert found["total"] == 1
    (item,) = found["items"]
    assert (item["route_id"], item["name"]) == (route.id, "Summit Trail")
    assert item["length_m"] == pytest.approx(667, abs=2)
    near, far = item["starts"]
    assert (near["name"], near["via"]) == ("Main Road", "Valley Trail")
    assert near["way_m"] == pytest.approx(3337, abs=5)
    assert near["length_m"] == pytest.approx(3337 + 667, abs=5)
    assert (far["name"], far["via"]) == ("Ridge Trailhead", "Ridge Trail")
    assert far["way_m"] > near["way_m"]


@pytest.mark.parametrize("which", [0, 1])
def test_the_admin_picks_where_it_starts(client, session, load, which):
    route = load()
    session.add(TrailPoint(route_id=route.id, name="Top", kind="peak", distance_m=600))
    session.commit()
    start = waiting(client)["items"][0]["starts"][which]

    res = answer(client, route, "start", at=start["at"])

    assert res.status_code == 200, res.text
    session.refresh(route)
    line = TrailLine.of(route.geometry)
    assert tuple(line.points[0]) == tuple(start["at"])
    assert tuple(line.points[-1]) == SUMMIT[-1]
    assert route.length_m == pytest.approx(start["length_m"], abs=1)
    assert res.json()["length_m"] == pytest.approx(route.length_m)
    top = session.exec(select(TrailPoint).where(TrailPoint.route_id == route.id)).one()
    assert top.distance_m == pytest.approx(start["way_m"] + 600, abs=1)
    assert waiting(client) == {"total": 0, "items": []}
    name = f"Summit Trail via {start['via']}"
    assert route.name == name

    # Importing again keeps the choice, and doesn't add the way twice
    length = route.length_m
    route = load()
    assert route.length_m == pytest.approx(length, abs=1)
    assert route.name == name
    assert waiting(client)["total"] == 0


def test_the_admin_picks_several_starts(client, session, load):
    route = load()
    original = route.id
    session.add(TrailPoint(route_id=route.id, name="Top", kind="peak", distance_m=600))
    notice = {"kind": "permit", "text": "Permit needed", "source_url": "https://x.org/"}
    session.add(TrailNotice(route_id=route.id, checked_on=date.today(), **notice))
    session.commit()
    near, far = waiting(client)["items"][0]["starts"]

    res = answer(client, route, "start", at=near["at"], also=[far["at"]])

    assert res.status_code == 200, res.text
    named = select(CanonicalRoute).where(CanonicalRoute.name.startswith("Summit"))
    first, second = session.exec(named.order_by(CanonicalRoute.id)).all()
    assert (first.id, first.name) == (original, "Summit Trail via Valley Trail")
    assert (second.name, second.osm_id) == ("Summit Trail via Ridge Trail", None)
    assert second.length_m == pytest.approx(far["length_m"], abs=1)
    assert TrailLine.of(second.geometry).points[0].tolist() == far["at"]
    on_second = TrailPoint.route_id == second.id
    top = session.exec(select(TrailPoint).where(on_second)).one()
    assert top.distance_m == pytest.approx(far["way_m"] + 600, abs=1)
    copied = select(TrailNotice).where(TrailNotice.route_id == second.id)
    assert session.exec(copied).one().text == "Permit needed"

    # Importing again leaves both as they are
    load()
    assert len(session.exec(named).all()) == 2
    assert waiting(client)["total"] == 0


def test_a_start_that_is_not_offered_changes_nothing(client, session, load):
    route = load()
    near = waiting(client)["items"][0]["starts"][0]
    res = answer(client, route, "start", at=near["at"], also=[[1.0, 1.0]])
    assert res.status_code == 409
    assert waiting(client)["total"] == 1
    assert len(session.exec(select(CanonicalRoute)).all()) == 3


@pytest.mark.parametrize(
    "way, name",
    [
        ({"via": "West Rim Trail", "start": "Grotto"}, "Top via West Rim Trail"),
        ({"via": None, "start": "Main Road"}, "Top via Main Road"),
        ({"via": None, "start": "Unnamed road"}, "Top"),
        ({"via": "Top Trail", "start": None}, "Top"),
    ],
)
def test_the_name_says_which_way(way, name):
    assert name_via("Top", way) == name
    assert have_same_name(name, "Top")


def test_a_via_ferrata_keeps_its_name():
    assert not have_same_name("Top via Ferrata", "Top")


def test_suggested_parts_are_found_again_when_the_start_changes(client, session, load):
    route = load()
    user = User(display_name="Hiker", username="hiker")
    session.add(user)
    session.flush()
    for on in (route.id, None):
        track = from_shape(LineString(SUMMIT), srid=4326)
        hike = Activity(user_id=user.id, source="gpx", raw_polyline=track)
        session.add(hike)
        session.flush()
        part = {"start_m": 0, "end_m": 500} if on else {}
        session.add(SectionSuggestion(activity_id=hike.id, route_id=on, **part))
    session.commit()
    answer(client, route, "start", at=[*VALLEY[0]])
    assert session.exec(select(SectionSuggestion)).all() == []


def test_a_trail_mapped_from_its_far_end(client, session, load):
    route = load(ways(SUMMIT[::-1]))
    session.add(TrailPoint(route_id=route.id, name="Top", kind="peak", distance_m=0))
    session.commit()
    start = waiting(client)["items"][0]["starts"][0]
    answer(client, route, "start", at=start["at"])
    session.refresh(route)
    assert to_shape(route.geometry).coords[-1] == SUMMIT[-1]
    top = session.exec(select(TrailPoint).where(TrailPoint.route_id == route.id)).one()
    assert top.distance_m == pytest.approx(route.length_m, abs=1)


def test_keeping_a_side_trail(client, session, load):
    route = load()
    length = route.length_m
    assert answer(client, route, "keep").status_code == 200
    assert answer(client, route, "keep").status_code == 409
    route = load()
    assert route.length_m == length and waiting(client)["total"] == 0


def test_a_question_goes_away_when_the_map_gets_better(client, session, load):
    load()
    load(access=[*ACCESS, place(15, SUMMIT[0], amenity="parking")])
    assert waiting(client)["total"] == 0
    assert session.exec(select(TrailApproach)).all() == []


def test_a_way_there_that_no_longer_fits(client, session, load):
    route = load()
    at = waiting(client)["items"][0]["starts"][0]["at"]
    assert answer(client, route, "start", at=[1.0, 2.0]).status_code == 409
    assert answer(client, route, "start", at=at).status_code == 200
    length = route.length_m
    moved = [(6.02, 50.05), (6.02, 50.056)]
    assert load(ways(moved)).length_m == length  # The old line is kept


@pytest.mark.parametrize("turned", [False, True])
@pytest.mark.parametrize(
    "line,first",
    [
        (SUMMIT, VALLEY),
        ([*VALLEY[2:], SUMMIT[-1]], VALLEY[:2]),  # Has the last part of the way
        ([*VALLEY, SUMMIT[-1]], []),  # Has all of it
        # Comes back to 70 m from where it starts
        ([SUMMIT[0], (6.02, 50.05), (5.999, 50.03)], VALLEY),
        # Ends beside the way there
        ([SUMMIT[0], (6.02, 50.03), (6.02, 50.015), (6.0005, 50.015)], VALLEY),
    ],
)
def test_the_way_there_is_added_once(line, first, turned):
    whole = join_way(VALLEY, LineString(line[::-1] if turned else line))
    assert list(dict.fromkeys(whole.coords)) == list(dict.fromkeys([*first, *line]))


def test_a_trail_that_starts_elsewhere_now_does_not_get_the_way_there():
    moved = [(6.02, 50.05), (6.02, 50.015), (6.0005, 50.015)]
    assert join_way(VALLEY, LineString(moved)) is None


def test_ways_that_add_little_are_not_asked_about(client, load):
    # 4.4 km long, 0.8 km from the road
    side = [(6.0, 50.007), (6.01, 50.007), (6.06, 50.007)]
    valley = [(6.0, 50.0), (6.0, 50.007), (6.0, 50.03)]
    load([way(901, "Valley Trail", valley), way(902, "Side Trail", side)])
    assert waiting(client)["total"] == 0


def test_without_access_nothing_is_asked(client, session):
    osm.import_trails(ways(), [], session)
    assert waiting(client)["total"] == 0


@pytest.mark.parametrize("action", ["start", "keep"])
def test_an_answer_during_an_import_waits_without_blocking_it(action):
    """Needs real commits, so it cleans up after itself."""
    line = LineString([(-140.0, 10.0), (-140.0, 10.1)])
    way_there = [[-140.0, 9.9], [-140.0, 10.0]]
    with Session(engine) as session:
        trail = CanonicalRoute(name="Race", geometry=from_shape(line, srid=4326))
        session.add(trail)
        session.flush()
        trail_id = trail.id
        joined = {"start": None, "via": None, "length_m": 11057, "line": way_there}
        approach = TrailApproach(route_id=trail_id, ways=[joined], missing_share=1)
        session.add(approach)
        session.commit()

    def give_answer():
        with Session(engine) as session:
            if action == "keep":
                return keep_as_is(trail_id, session)
            return start_at(trail_id, tuple(way_there[0]), session)

    trails = select(CanonicalRoute).where(CanonicalRoute.id == trail_id)
    questions = select(TrailApproach).where(TrailApproach.route_id == trail_id)
    waits = text(
        "SELECT count(*) FROM pg_stat_activity "
        "WHERE wait_event_type = 'Lock' AND datname = current_database()"
    )
    try:
        with ThreadPoolExecutor(1) as pool, Session(engine) as importing:
            importing.exec(trails.with_for_update()).one()
            answered = pool.submit(give_answer)
            with engine.connect() as other:
                for _ in range(100):
                    if other.execute(waits).scalar():
                        break
                    other.rollback()
                    time.sleep(0.05)
                else:
                    pytest.fail("The answer didn't wait for the import")
            try:
                importing.exec(questions.with_for_update(nowait=True)).one()
            finally:
                importing.rollback()
            answered.result(timeout=10)
        with Session(engine) as session:
            assert session.exec(questions).one().status != "pending"
    finally:
        with Session(engine) as session:
            session.exec(delete(CanonicalRoute).where(CanonicalRoute.id == trail_id))
            session.commit()


@pytest.mark.parametrize("action", ["start", "keep"])
def test_only_admins_answer(client, session, load, action):
    route = load()
    app.dependency_overrides.pop(get_current_admin_user)
    assert client.get(f"{API}/admin/approaches").status_code in (401, 403)
    assert answer(client, route, action, at=[6, 50]).status_code in (401, 403)


def test_waiting_trails_are_found_by_name(client, session):
    session.add(User(display_name="Ana", username="ana", is_admin=True))
    for osm_id, name in [(1, "Search_Me Falls"), (2, "Other Ridge")]:
        line = from_shape(LineString(SUMMIT), srid=4326)
        route = CanonicalRoute(name=name, osm_id=osm_id, geometry=line, length_m=667)
        session.add(route)
        session.flush()
        session.add(TrailApproach(route_id=route.id, ways=[], missing_share=1))
    session.flush()

    def found(q):
        results = client.get(f"{API}/admin/approaches", params={"q": q}).json()
        return results["total"], [item["name"] for item in results["items"]]

    assert found(" search_me ") == (1, ["Search_Me Falls"])
    assert found("h_m") == (1, ["Search_Me Falls"])
    assert found("%") == (0, [])


def test_a_clear_way_adds_the_whole_hike_once(client, session, load):
    # Parking where the road meets the path
    parking = place(15, VALLEY[0], amenity="parking", name="Valley Parking")
    route = load(access=[*ACCESS, parking])

    both = ["Summit Trail via Valley Trail", "Summit Trail via Ridge Trail"]
    assert add_full_hikes(session, dry_run=True) == both
    assert waiting(client)["total"] == 1
    assert add_full_hikes(session) == both

    whole = session.exec(
        select(CanonicalRoute).where(
            CanonicalRoute.name == "Summit Trail via Valley Trail"
        )
    ).one()
    session.refresh(route)
    assert route.length_m == pytest.approx(667, abs=2)  # The short one stays
    assert whole.length_m == pytest.approx(3337 + 667, abs=5)
    assert waiting(client)["total"] == 0
    load(access=[*ACCESS, parking])
    assert add_full_hikes(session) == []


def test_a_way_from_a_bare_road_still_waits(client, session, load):
    # Without the named trailhead on the other side
    load(access=ACCESS[:2])
    assert add_full_hikes(session) == []
    assert waiting(client)["total"] == 2  # Neither short trail has a named start


def test_a_way_there_that_the_trail_has_already_adds_no_hike(session, load):
    parking = place(15, VALLEY[0], amenity="parking", name="Valley Parking")
    route = load(access=[*ACCESS, parking])
    approach = session.get(TrailApproach, route.id)
    line = list(to_shape(route.geometry).coords)
    lon, lat = line[0][:2]
    short = [(lon, lat - 0.001), (lon, lat)]
    approach.ways = [{**way, "line": short} for way in approach.ways]
    session.add(approach)
    session.flush()
    assert add_full_hikes(session, dry_run=True) == []


def test_a_start_along_the_same_way_adds_no_second_hike(session, load):
    # Parking at the road, and more 1.1 km up the same trail
    lots = [
        place(15, VALLEY[0], amenity="parking", name="Valley Parking"),
        place(16, VALLEY[1], amenity="parking", name="Upper Parking"),
    ]
    load(access=[*ACCESS[:2], *lots])
    assert [n for n in add_full_hikes(session) if n.startswith("Summit")] == [
        "Summit Trail via Valley Trail"
    ]
