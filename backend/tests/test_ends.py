"""Imported trails that go on past the place they are named after."""

import pytest
from geoalchemy2.shape import from_shape, to_shape
from shapely.geometry import LineString
from sqlmodel import select

from app.api.deps import get_current_admin_user
from app.main import app
from app.models.models import (
    CanonicalRoute,
    OfficialTrail,
    TrailApproach,
    TrailEnd,
    TrailNotice,
    TrailPoint,
)
from app.services import osm
from app.services.approaches import PathNetwork
from app.services.sections import get_or_create_section
from app.services.trail_line import TrailLine

API = "/api/v1"
# 5.6 km north from a road, past a lake after 2.2 km. 0.01 degrees of latitude is 1112 m.
LINE = [(6.0, 50.0), (6.0, 50.01), (6.0, 50.02), (6.0, 50.03), (6.0, 50.05)]
FIRST, LAST = [6.0, 50.0], [6.0, 50.05]


def way(name="Gem Lake Trail", line=LINE):
    tags = {"name": name, "highway": "path", "hiking": "yes"}
    points = [{"lon": lon, "lat": lat} for lon, lat in line]
    return {"type": "way", "id": 901, "tags": tags, "geometry": points}


def node(id, at, **tags):
    return {"type": "node", "id": id, "lon": at[0], "lat": at[1], "tags": tags}


def lake(lat=50.02, lon=6.001, name="Gem Lake", natural="water"):
    middle = {"lon": lon, "lat": lat}
    tags = {"name": name, "natural": natural}
    return {"type": "way", "id": 5, "center": middle, "nodes": [], "tags": tags}


PARKING = node(11, FIRST, amenity="parking")
TRAILHEAD = node(12, FIRST, highway="trailhead", name="Lumpy Ridge")
FAR_PARKING = node(13, LAST, amenity="parking")


@pytest.fixture
def load(session):
    def load(element=None, context=None, access=(PARKING, TRAILHEAD)):
        element = element or way()
        context = [lake()] if context is None else context
        network = PathNetwork([element], list(access))
        osm.import_trails([element], context, session, network)
        found = select(CanonicalRoute).where(CanonicalRoute.osm_id == 901)
        return session.exec(found.execution_options(populate_existing=True)).one()

    return load


def waiting(client):
    return client.get(f"{API}/admin/ends").json()


def answer(client, route, action, **body):
    return client.post(f"{API}/admin/ends/{route.id}/{action}", json=body)


def test_the_admin_ends_it_at_its_lake(client, session, load):
    route = load()
    for name, at in (("Bridge", 1000), ("Pass", 4000)):
        point = TrailPoint(route_id=route.id, name=name, kind="pass", distance_m=at)
        session.add(point)
    session.commit()
    whole_m = route.length_m
    assert whole_m == pytest.approx(5562, abs=5)
    (item,) = waiting(client)["items"]
    assert (item["route_id"], item["place"]) == (route.id, "Gem Lake")
    assert item["length_m"] == pytest.approx(whole_m)
    (start,) = item["starts"]
    assert (start["at"], start["name"]) == (FIRST, "Lumpy Ridge")
    assert start["length_m"] == pytest.approx(2225, abs=5)
    assert route.length_m == whole_m  # Nothing changes until there is an answer

    res = answer(client, route, "end", at=start["at"])

    assert res.status_code == 200, res.text
    session.refresh(route)
    assert route.length_m == pytest.approx(start["length_m"], abs=1)
    points = select(TrailPoint.name).where(TrailPoint.route_id == route.id)
    assert session.exec(points).all() == ["Bridge"]
    assert waiting(client) == {"total": 0, "items": []}
    # Importing again keeps the answer
    line = to_shape(route.geometry)
    assert to_shape(load().geometry).equals_exact(line, 1e-9)
    assert waiting(client)["total"] == 0
    assert session.exec(select(TrailApproach)).all() == []


def test_people_can_set_out_from_both_ends(client, session, load):
    route = load(context=[lake(50.03)], access=[PARKING, FAR_PARKING])
    section, _ = get_or_create_section(route.id, 4000, 5000, "Top", session)
    session.commit()
    before = to_shape(section.geometry)
    (item,) = waiting(client)["items"]
    assert [start["at"] for start in item["starts"]] == [FIRST, LAST]

    assert answer(client, route, "end", at=LAST).status_code == 200

    session.refresh(route)
    session.refresh(section)
    line = TrailLine.of(route.geometry)
    assert tuple(line.points[0]) == tuple(LAST)
    assert line.length == pytest.approx(2225, abs=5)
    # The section is where it was on the ground
    assert section.start_m == pytest.approx(562, abs=5)
    assert to_shape(section.geometry).reverse().equals_exact(before, 1e-6)
    again = load(context=[lake(50.03)], access=[PARKING, FAR_PARKING])
    assert again.length_m == pytest.approx(line.length)


def test_keeping_all_of_it(client, load):
    route = load()
    length = route.length_m
    assert answer(client, route, "keep").status_code == 200
    assert answer(client, route, "keep").status_code == 409
    assert answer(client, route, "end", at=FIRST).status_code == 409
    assert load().length_m == length
    assert waiting(client)["total"] == 0


@pytest.mark.parametrize(
    "start_m,end_m,message", [(3000, 5000, "past Gem Lake"), (0, 2200, "already has")]
)
def test_sections_that_would_be_lost(client, session, load, start_m, end_m, message):
    route = load()
    length = route.length_m
    get_or_create_section(route.id, start_m, end_m, "Part", session)
    session.commit()
    res = answer(client, route, "end", at=FIRST)
    assert res.status_code == 409 and message in res.json()["detail"]
    session.refresh(route)
    assert route.length_m == length and waiting(client)["total"] == 1


def test_a_mile_marker_keeps_it_from_turning(client, session, load):
    route = load(access=[FAR_PARKING])
    # An import would have turned it round, but for a notice like this
    line = LineString(LINE)
    route.geometry = from_shape(line, srid=4326)
    session.add(
        TrailNotice(
            route_id=route.id,
            kind="caution",
            text="Washed out at mile 2.",
            source_url="https://example.org",
            checked_on="2026-12-25",
        )
    )
    session.commit()
    res = answer(client, route, "end", at=LAST)
    assert res.status_code == 409 and "mile" in res.json()["detail"]
    session.refresh(route)
    assert to_shape(route.geometry).equals(line)


@pytest.mark.parametrize(
    "change",
    [
        {"context": [lake(50.047)]},  # Ends just past it
        {"context": [lake(name="Mud Lake")]},
        {"context": [lake(lon=6.01)]},  # 700 m to the side
        {"context": [lake(natural="saddle")]},  # Trails go through passes
        {"access": []},  # Nobody starts there
        {"element": way(line=[*LINE, (6.02, 50.05), (6.0, 50.0)])},
    ],
)
def test_what_is_not_asked_about(client, load, change):
    load(**change)
    assert waiting(client)["total"] == 0


def test_a_question_goes_away_when_the_map_gets_better(client, session, load):
    load()
    assert waiting(client)["total"] == 1
    load(way(line=LINE[:3]))
    assert session.exec(select(TrailEnd)).all() == []


def test_a_line_that_moved_is_not_used(client, session, load):
    route = load()
    assert answer(client, route, "end", at=[1.0, 2.0]).status_code == 409
    assert answer(client, route, "end", at=FIRST).status_code == 200
    length = route.length_m
    moved = [(lon + 0.01, lat) for lon, lat in LINE]
    assert load(way(line=moved)).length_m == length


def test_the_official_line_ends_there_too(client, session, load):
    route = load()
    assert answer(client, route, "end", at=FIRST).status_code == 200
    official = [[lon + 0.0001, lat] for lon, lat in LINE[::-1]]
    row = OfficialTrail(
        route_id=route.id,
        name="Gem Lake Trail",
        source="National Park Service",
        line=official,
        length_m=5562,
    )
    session.add(row)
    session.commit()
    (item,) = client.get(f"{API}/admin/official").json()["items"]
    assert item["length_m"] == pytest.approx(2225, abs=5)
    use = client.post(f"{API}/admin/official/{row.id}/use")
    assert use.status_code == 200, use.text
    session.refresh(route)
    assert route.length_m == pytest.approx(2225, abs=5)
    assert load().length_m == pytest.approx(2225, abs=5)


@pytest.mark.parametrize("action", ["end", "keep"])
def test_only_admins_answer(client, load, action):
    route = load()
    app.dependency_overrides.pop(get_current_admin_user)
    assert client.get(f"{API}/admin/ends").status_code in (401, 403)
    assert answer(client, route, action, at=FIRST).status_code in (401, 403)
