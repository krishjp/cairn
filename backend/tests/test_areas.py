"""Which park or forest a trail is in."""

import pytest
from geoalchemy2.shape import from_shape
from shapely.geometry import LineString
from sqlmodel import Session, delete, select

from app import add_areas as command
from app.api.deps import get_current_admin_user
from app.core.db import engine
from app.main import app
from app.models.models import CanonicalRoute, ImportedArea, OfficialTrail, User
from app.services import osm
from app.services.areas import area_of, areas_query, read_areas, set_areas
from app.services.sections import get_or_create_section

API = "/api/v1"
# In the sea off Africa, where no trail of another test is
BBOX = "0.9,0.9,1.3,1.3"


def ring(west, south, east, north):
    corners = [(west, south), (east, south), (east, north), (west, north)]
    return [{"lon": x, "lat": y} for x, y in [*corners, corners[0]]]


def park(name, *sides, **tags):
    return {
        "type": "way",
        "tags": {"name": name, "boundary": "protected_area", **tags},
        "geometry": ring(*sides),
    }


# Side by side, with a monument made of a part of the forest and a preserve in the park
ELEMENTS = [
    park("Fern Preserve", 1.0, 1.0, 1.05, 1.05),
    park("Old Rocks National Monument", 1.12, 1.0, 1.15, 1.05),
    park("Tall National Forest", 1.1, 1.0, 1.2, 1.1),
    park("Fern State Park", 1.0, 1.0, 1.1, 1.1),
]
AREAS = read_areas(ELEMENTS)


def test_a_trail_is_in_the_park_that_holds_all_of_it():
    assert area_of(LineString([(1.06, 1.06), (1.09, 1.08)]), AREAS) == "Fern State Park"
    assert area_of(LineString([(1.4, 1.4), (1.5, 1.5)]), AREAS) is None


def test_no_park_is_better_than_the_wrong_one():
    # A tenth of it is in the forest next door
    assert area_of(LineString([(1.01, 1.08), (1.11, 1.08)]), AREAS) is None
    # Along the line between them, where the map can't tell
    border = LineString([(1.1001, 1.06), (1.0999, 1.07), (1.1001, 1.08)])
    assert area_of(border, AREAS) is None


def test_a_boundary_drawn_a_little_off_does_not_matter():
    # 13% of it is up to 20 m outside the southern edge, with no other park there
    line = LineString([(1.07, 1.001), (1.075, 1.0), (1.0765, 0.99985), (1.0765, 1.004)])
    outside = line.difference(AREAS[0].shape).length / line.length
    assert 0.1 < outside < 0.2
    assert area_of(line, AREAS) == "Fern State Park"


def test_where_areas_overlap_it_is_the_park_or_forest_itself():
    in_preserve = LineString([(1.01, 1.01), (1.02, 1.02)])
    in_monument = LineString([(1.13, 1.01), (1.14, 1.02)])
    assert area_of(in_preserve, AREAS) == "Fern State Park"
    assert area_of(in_monument, AREAS) == "Tall National Forest"
    # A national park abroad goes by its class
    vanoise = park("Parc de la Vanoise", 1.0, 1.0, 1.3, 1.3, protect_class="2")
    assert (
        area_of(in_monument, read_areas([*ELEMENTS, vanoise]))
        == vanoise["tags"]["name"]
    )


def test_boundaries_in_pieces_with_holes():
    around, hole = ring(1.0, 1.0, 1.1, 1.1), ring(1.04, 1.04, 1.06, 1.06)
    relation = {
        "type": "relation",
        "tags": {"name": "Ring Park"},
        "members": [
            {"type": "way", "role": "outer", "geometry": around[:3]},
            {"type": "way", "role": "outer", "geometry": around[2:]},
            {"type": "way", "role": "inner", "geometry": hole},
            {"type": "node", "role": "label", "lon": 1.0, "lat": 1.0},
        ],
    }
    (found,) = read_areas([relation])
    assert found.shape.area == pytest.approx(0.01 - 0.0004)
    # With a piece missing, nobody knows what is inside
    relation["members"].pop(1)
    assert read_areas([relation]) == []


@pytest.fixture
def add(session):
    def add(name, *coords, **fields):
        route = CanonicalRoute(
            name=name, geometry=from_shape(LineString(coords), 4326), **fields
        )
        session.add(route)
        session.flush()
        return route

    return add


def test_only_trails_from_a_map_get_one(session, add):
    line = [(1.01, 1.01), (1.03, 1.03)]
    mapped = add("Mapped", *line, osm_id=-991)
    section, _ = get_or_create_section(mapped.id, 0, 1500, "Part", session)
    named = add("By a hiker", *line)
    official = add("Official", *line)
    session.add(
        OfficialTrail(
            route_id=official.id,
            name="Official",
            source="NPS",
            line=[],
            length_m=1,
            status="used",
        )
    )
    session.flush()
    assert set_areas(AREAS, BBOX, session) == (3, 0)
    assert {r.area for r in (mapped, section, official)} == {"Fern State Park"}
    assert named.area is None
    # A new section is where its trail is
    new, _ = get_or_create_section(mapped.id, 1600, 3000, "Other part", session)
    assert new.area == "Fern State Park"


def test_a_later_look_corrects_it(session, add):
    moved = add("Moved", (1.4, 1.4), (1.41, 1.41), osm_id=-992, area="Fern State Park")
    # Mostly outside the box, so its park may be missing from what was fetched
    leaves = add("Leaves", (1.29, 1.29), (1.9, 1.9), osm_id=-993, area="Far Park")
    set_areas(AREAS, BBOX, session)
    assert leaves.area == "Far Park"
    set_areas(AREAS, "1.35,1.35,1.45,1.45", session)
    assert moved.area is None


def test_the_command_can_be_run_again(session, add, monkeypatch, capsys):
    trail = add("Fern Trail", (1.01, 1.01), (1.03, 1.03), osm_id=-994)
    near = add("Near Trail", (1.06, 1.06), (1.07, 1.07), osm_id=-995)
    asked = []

    def answer(query):
        asked.append(query)
        return ELEMENTS if "is_in(1.04" in query else None

    monkeypatch.setattr(osm, "_overpass", answer)
    ours = [box for box in command.boxes(session) if box.startswith("1.009")]
    assert len(ours) == 1  # Asked about together
    monkeypatch.setattr(command, "boxes", lambda _: ours)
    assert command.add_areas(session)
    assert command.add_areas(session)
    assert trail.area == near.area == "Fern State Park"
    # Without an answer they keep it
    monkeypatch.setattr(osm, "_overpass", lambda _: None)
    assert not command.add_areas(session)
    assert trail.area == "Fern State Park"
    assert "Run this again later" in capsys.readouterr().out


def test_asks_for_areas_around_the_box_too():
    query = areas_query(BBOX)
    assert "is_in(1.100000,1.100000)" in query
    assert f"({BBOX})" in query


def test_an_import_stores_the_park(monkeypatch):
    """Even when the park can't be looked up, the trails are imported."""
    calls = []
    monkeypatch.setattr(
        osm, "fetch_hiking_routes", lambda _: [{"type": "relation", "id": 1}]
    )
    monkeypatch.setattr(osm, "fetch_named_paths", lambda _: [])
    monkeypatch.setattr(osm, "fetch_links", lambda _: [])
    for name in ("fetch_trail_context", "fetch_access", "fetch_official_trails"):
        monkeypatch.setattr(osm, name, lambda _: None)
    monkeypatch.setattr(osm, "import_trails", lambda *_: calls.append("import") or 7)
    monkeypatch.setattr(osm, "set_areas", lambda *args: calls.append(args[:2]))
    monkeypatch.setattr(osm, "_overpass", lambda _: ELEMENTS)
    assert osm.seed_canonical_routes(BBOX) == 7
    (_, (areas, bbox)) = calls
    assert (len(areas), bbox) == (4, BBOX)
    calls.clear()
    monkeypatch.setattr(osm, "_overpass", lambda _: None)
    assert osm.seed_canonical_routes(BBOX) == 7
    assert calls == ["import"]
    # Once, though it was imported twice
    with Session(engine) as session:
        here = delete(ImportedArea).where(ImportedArea.south == 0.9)
        assert session.exec(here).rowcount == 1
        session.commit()


def test_hikers_see_and_search_the_park(client, session, add):
    session.add(User(display_name="Hiker", username="area_hiker"))
    line = [(1.01, 1.01), (1.03, 1.03)]
    one = add("Zz Rim Trail", *line, osm_id=-996, area="Fernzz State Park")
    two = add("Zz Rim Trail", *line, osm_id=-997)
    named = add("Fernzz Path", *line, osm_id=-998)
    get_or_create_section(one.id, 0, 1500, "Zz part", session)

    def search(q):
        return client.get(f"{API}/routes/search", params={"q": q}).json()

    assert [(r["id"], r["area"]) for r in search("zz rim")] == [
        (one.id, "Fernzz State Park"),
        (two.id, None),
    ]
    # By the park: trails called that first, and no sections
    assert [r["id"] for r in search("fernzz")] == [named.id, one.id]
    assert client.get(f"{API}/ranking/route/{one.id}").json()["area"] == one.area
    assert (
        session.exec(
            select(CanonicalRoute.area).where(CanonicalRoute.id == two.id)
        ).one()
        is None
    )


def test_admins_see_the_areas_imported(client, session):
    session.add(ImportedArea(south=1.1, west=-3.2, north=1.6, east=-2.8))
    session.flush()
    url = f"{API}/admin/imported-areas"
    as_admin = app.dependency_overrides.pop(get_current_admin_user)
    assert client.get(url).status_code == 403
    app.dependency_overrides[get_current_admin_user] = as_admin
    assert [-3.2, 1.1, -2.8, 1.6] in client.get(url).json()
