"""Our trails compared with the government's, and an admin's answer."""

import pytest
from geoalchemy2.shape import to_shape
from shapely.geometry import LineString
from sqlalchemy import text
from sqlmodel import select

from app.api.deps import get_current_admin_user
from app.main import app
from app.models.models import CanonicalRoute, OfficialTrail, TrailApproach, TrailPoint
from app.services import official, osm
from app.services.official import join_official, same_name
from app.services.trail_line import TrailLine

API = "/api/v1"
BBOX = "49.9,5.9,50.1,6.1"
# North from a road. 0.01 degrees of latitude is 1112 m.
VALLEY = [(6.0, 50.0), (6.0, 50.01), (6.0, 50.02), (6.0, 50.03)]
# The same path as another map draws it, 7 m to the side
SHIFTED = [(6.0001, lat) for _, lat in VALLEY]
FURTHER = [*SHIFTED, (6.0001, 50.04)]
LAKE = [(6.05, 50.0), (6.05, 50.02)]


def way(id, name, points):
    geometry = [{"lon": lon, "lat": lat} for lon, lat in points]
    tags = {"name": name, "highway": "path", "hiking": "yes"}
    return {"type": "way", "id": id, "tags": tags, "geometry": geometry}


def feature(name, *lines, **about):
    shape = {"type": "MultiLineString", "coordinates": [list(line) for line in lines]}
    about = {"name": name, "sourceoriginator": "National Park Service", **about}
    return {"type": "Feature", "properties": about, "geometry": shape}


@pytest.fixture
def load(session):
    def load(*features, ways=None):
        ways = ways or [way(901, "Valley Trail", VALLEY)]
        osm.import_trails(ways, None, session, official=(list(features), BBOX))
        found = select(CanonicalRoute).where(CanonicalRoute.osm_id == ways[-1]["id"])
        return session.exec(found.execution_options(populate_existing=True)).one()

    return load


def waiting(client):
    return client.get(f"{API}/admin/official").json()


def answer(client, item, action, **body):
    url = f"{API}/admin/official/{item['id']}/{action}"
    return client.post(url, json=body or None)


@pytest.mark.parametrize("line", [SHIFTED, SHIFTED[:3], SHIFTED[::-1]])
def test_trails_that_agree_or_are_named_for_less_are_not_asked_about(
    client, load, line
):
    load(feature("Valley", line))
    assert waiting(client) == {"total": 0, "items": []}


def test_ours_going_a_little_further_is_not_asked_about(client, load):
    # 330 m further, of which 290 m is over 40 m from the official line's end
    ours = [way(901, "Valley Trail", VALLEY[:3])]
    load(feature("Valley", [*SHIFTED[:2], (6.0001, 50.01703)]), ways=ours)
    assert waiting(client)["total"] == 0


@pytest.mark.parametrize("is_ours", [True, False])
def test_the_same_ground_measured_differently_is_asked_about(client, load, is_ours):
    # Switchbacks 30 m wide, which the other map draws as a straight line
    turns = [(6.0 + i % 2 * 0.0004, 50.0 + i * 0.0002) for i in range(151)]
    lines = [turns, VALLEY] if is_ours else [VALLEY, turns]
    load(feature("Valley", lines[1]), ways=[way(901, "Valley Trail", lines[0])])
    assert waiting(client)["total"] == 1


def test_use_the_official_line(client, session, load):
    # In two pieces that run the other way
    pieces = FURTHER[2:][::-1], FURTHER[:3][::-1]
    route = load(feature("Valley Trail", *pieces))
    session.add(TrailPoint(route_id=route.id, name="Bridge", kind="x", distance_m=2224))
    session.commit()
    (item,) = waiting(client)["items"]
    assert item["source"] == "National Park Service"
    assert item["length_m"] == pytest.approx(4449, abs=5)
    assert item["ours"]["length_m"] == pytest.approx(3337, abs=5)

    res = answer(client, item, "use")

    assert res.json() == {"route_id": route.id}
    session.refresh(route)
    assert route.length_m == pytest.approx(4449, abs=5)
    assert to_shape(route.geometry).coords[0] == FURTHER[0]  # Still starts at the road
    bridge = session.exec(select(TrailPoint)).one()
    assert bridge.distance_m == pytest.approx(2224, abs=5)
    assert answer(client, item, "skip").status_code == 409

    # Importing again keeps it
    assert load(feature("Valley Trail", *pieces)).length_m == route.length_m
    assert waiting(client)["total"] == 0


def test_keep_ours(client, load):
    route = load(feature("Valley Trail", FURTHER))
    length = route.length_m
    assert answer(client, waiting(client)["items"][0], "skip").status_code == 200
    assert load(feature("Valley Trail", FURTHER)).length_m == length
    assert waiting(client)["total"] == 0


def test_a_question_goes_away_when_the_maps_agree(client, session, load):
    load(feature("Valley Trail", FURTHER))
    load(feature("Valley Trail", SHIFTED))
    assert session.exec(select(OfficialTrail)).all() == []


def test_add_a_missing_trail(client, session, load):
    load(feature("Lake Trl", LAKE))
    (item,) = waiting(client)["items"]
    assert (item["name"], item["ours"]) == ("Lake Trl", None)
    assert answer(client, item, "use", name="x").status_code == 422
    added = answer(client, item, "use", name="Lake Trail").json()["route_id"]
    route = session.get(CanonicalRoute, added)
    assert (route.name, route.osm_id) == ("Lake Trail", None)
    assert route.length_m == pytest.approx(TrailLine(LAKE).length)

    load(feature("Lake Trl", LAKE))
    assert waiting(client)["total"] == 0
    # OpenStreetMap gets it too: still one trail
    again = load(feature("Lake Trl", LAKE), ways=[way(905, "Lake Trail", LAKE)])
    assert again.id == added


# Two trails called the same, 150 m apart
WEST, EAST = LAKE, [(6.0521, 50.0), (6.0521, 50.018)]


def test_trails_nearby_with_the_same_name_keep_their_own_questions(client, load):
    both = feature("Lake Trail", WEST), feature("Lake Trail", EAST)
    for _ in range(3):
        load(*both)
        items = waiting(client)["items"]
        assert [round(item["length_m"], -1) for item in items] == [2220, 2000]
    answer(client, items[0], "skip")
    added = answer(client, items[1], "use").json()["route_id"]
    load(*both)
    assert waiting(client)["total"] == 0
    # A new one beside an answered one is still asked about
    further = feature("Lake Trail", [(6.0542, 50.0), (6.0542, 50.03)])
    route = load(*both, further)
    (item,) = waiting(client)["items"]
    assert item["length_m"] == pytest.approx(3337, abs=5) and added != route.id


def test_a_question_about_our_trail_and_one_beside_it(client, session, load):
    ways = [way(906, "Lake Trail", [(6.0479, 50.0), (6.0479, 50.01)])]
    route = load(ways=ways)
    for route_id, line in ((None, EAST), (route.id, WEST)):
        about = {"name": "Lake Trail", "source": "x", "length_m": 1}
        row = OfficialTrail(route_id=route_id, line=[*map(list, line)], **about)
        session.add(row)
        session.commit()
    for _ in range(2):
        load(feature("Lake Trail", WEST), feature("Lake Trail", EAST), ways=ways)
        rows = session.exec(select(OfficialTrail)).all()
        lines = {row.route_id: LineString(row.line) for row in rows}
        assert lines == {route.id: LineString(WEST), None: LineString(EAST)}


def test_a_missing_trail_in_pieces_that_we_have_now_is_asked_about_once(client, load):
    pieces = [feature("Lake Trail", WEST), feature("Lake Trail", EAST)]
    load(*pieces)
    assert waiting(client)["total"] == 2
    ours = [way(906, "Lake Trail", [(6.0510, 50.0), (6.0510, 50.01)])]
    route = load(*pieces, ways=ours)
    (item,) = waiting(client)["items"]
    assert item["ours"]["name"] == route.name


@pytest.mark.parametrize("missing_m", [0, 2000])
def test_an_answer_given_during_an_import_stays(
    client, session, load, monkeypatch, missing_m
):
    load(feature("Lake Trail", LAKE))

    def answered_meanwhile(*_):
        # As from another connection, so the session doesn't know
        session.connection().execute(
            text("UPDATE official_trails SET status = 'skipped'")
        )
        return missing_m

    monkeypatch.setattr(official, "_missing_m", answered_meanwhile)
    load(feature("Lake Trail", LAKE))
    query = select(OfficialTrail).execution_options(populate_existing=True)
    assert session.exec(query).one().status == "skipped"


def test_leave_out_a_missing_trail(client, load):
    load(feature("Lake Trail", LAKE))
    answer(client, waiting(client)["items"][0], "skip")
    load(feature("Lake Trail", LAKE))
    assert waiting(client)["total"] == 0


def test_a_trail_we_have_under_another_name_is_not_missing(client, load):
    load(feature("Old Mill Trail", SHIFTED))
    assert waiting(client)["total"] == 0


def test_a_trail_that_goes_on_along_our_others_is_not_asked_about(client, load):
    ridge = way(907, "Ridge Trail", [VALLEY[-1], (6.0, 50.05)])
    valley = way(901, "Valley Trail", VALLEY)
    load(feature("Valley Trail", FURTHER), ways=[ridge, valley])
    assert waiting(client)["total"] == 0


def test_the_official_line_is_offered_for_the_trail_it_follows(client, load):
    # The other one is longer, and 100 m to the side
    long = way(908, "Valley Trail", [(6.0014, 49.98), (6.0014, 50.03)])
    route = load(feature("Valley", FURTHER), ways=[long, way(901, "Valley", VALLEY)])
    (item,) = waiting(client)["items"]
    assert item["ours"]["length_m"] == pytest.approx(route.length_m)
    assert answer(client, item, "use").json() == {"route_id": route.id}


def test_a_trail_past_the_edge_is_not_compared(client, load):
    long = [(6.0, 50.0), (6.0, 50.2)]
    load(feature("Valley Trail", [*SHIFTED, (6.01, 50.03)], long))
    assert waiting(client)["total"] == 0


SUMMIT = [(6.0, 50.03), (6.0, 50.036)]
SUMMIT_WAYS = [way(902, "Summit Trail", SUMMIT)]


@pytest.fixture
def approach(session, load):
    """Our Summit Trail starts at its end of the Valley Trail, 3337 m from the road."""
    route = load(ways=SUMMIT_WAYS)
    joined = {"start": None, "via": None, "length_m": 3337, "line": VALLEY}
    approach = TrailApproach(route_id=route.id, ways=[joined], missing_share=5)
    session.add(approach)
    session.commit()
    return approach


# The official line has none, half or all of the way there
@pytest.mark.parametrize("way_there", [[], VALLEY[2:3], VALLEY[:3]])
def test_the_way_to_the_start_stays(client, session, load, approach, way_there):
    line = [*way_there, *SUMMIT, (6.0, 50.04)]
    further = feature("Summit Trail", line[::-1])
    load(further, ways=SUMMIT_WAYS)
    assert waiting(client)["total"] == 0  # Where it starts comes first
    approach.status = "joined"
    session.commit()
    route = load(further, ways=SUMMIT_WAYS)
    (item,) = waiting(client)["items"]
    assert item["length_m"] == pytest.approx(4449, abs=5)
    assert answer(client, item, "use").status_code == 200
    for _ in range(2):
        assert route.length_m == pytest.approx(4449, abs=5)
        coords = to_shape(route.geometry).coords
        assert (coords[0], coords[-1]) == (VALLEY[0], (6.0, 50.04))
        route = load(further, ways=SUMMIT_WAYS)


def test_an_official_line_with_the_way_we_added_agrees(client, session, load, approach):
    approach.status = "joined"
    session.commit()
    load(feature("Summit Trail", [*SHIFTED, SUMMIT[-1]]), ways=SUMMIT_WAYS)
    assert waiting(client)["total"] == 0


def test_names():
    assert same_name("Cable Mountain") == same_name("Cable Mountain Trail")
    assert same_name("Pa'rus Trail") == same_name("The Parus Trail")
    assert same_name("Rim Trail") != same_name("East Rim Trail")
    skipped = [
        feature("Bike Path", LAKE),
        feature("Tenaya Lake Sidewalk", LAKE),
        feature("Horse Trail", LAKE, hikerpedestrian="No"),
        feature(None, LAKE),
    ]
    assert join_official(skipped) == []
    assert len(join_official([feature("Road to Nowhere", LAKE)])) == 1


FOREST = {"sourceoriginator": "U.S. Forest Service"}


def test_two_agencies_maps_of_a_trail_are_not_joined_end_to_end():
    # The other map is 20 m to the side, a little shorter, and meets it at the top
    other = [(6.0003, 50.002), (6.0003, 50.02), (6.0, 50.03)]
    (trail,) = join_official(
        [feature("Mule Pass", other, **FOREST), feature("Mule Pass", VALLEY)]
    )
    assert trail["source"] == "National Park Service"
    assert list(trail["line"].coords) == VALLEY


@pytest.mark.parametrize("start", [50.03, 50.025])  # Where one ends, or before that
def test_a_trail_that_goes_on_in_another_agencys_land_is_one(start):
    beyond = [(6.0001, start), (6.0001, 50.04), (6.0001, 50.05)]
    (trail,) = join_official(
        [feature("Mule Pass", beyond, **FOREST), feature("Mule Pass", VALLEY)]
    )
    assert TrailLine.of(trail["line"]).length == pytest.approx(5562, abs=30)
    ends = {trail["line"].coords[0], trail["line"].coords[-1]}
    assert ends == {VALLEY[0], beyond[-1]}


def test_fetches_every_page_or_nothing(monkeypatch):
    asked = []

    class Page:
        def __init__(self, found):
            self.found = found

        def raise_for_status(self):
            pass

        def json(self):
            return self.found

    def get(url, params, **_):
        asked.append(params["resultOffset"])
        size = 2 if params["resultOffset"] == 0 else 1
        return Page({"features": [feature("Lake Trail", LAKE)] * size})

    monkeypatch.setattr(official, "PAGE_SIZE", 2)
    monkeypatch.setattr(official.requests, "get", get)
    assert len(official.fetch_official_trails(BBOX)) == 3
    assert asked == [0, 2]
    error = Page({"error": {"code": 500}})
    monkeypatch.setattr(official.requests, "get", lambda *a, **k: error)
    assert official.fetch_official_trails(BBOX) is None


@pytest.mark.parametrize("action", ["use", "skip"])
def test_only_admins_answer(client, session, load, action):
    load(feature("Lake Trail", LAKE))
    (item,) = waiting(client)["items"]
    for user in session.info["added_users"]:
        user.is_admin = False
    app.dependency_overrides.pop(get_current_admin_user)
    assert client.get(f"{API}/admin/official").status_code in (401, 403)
    assert answer(client, item, action).status_code in (401, 403)
