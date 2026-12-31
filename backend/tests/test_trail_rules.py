"""Which trails on the map aren't for hikers, and what happens to those we have."""

import logging

import pytest
from geoalchemy2.shape import to_shape
from sqlmodel import select

from app.models.models import CanonicalRoute, OfficialTrail
from app.services import osm
from app.services.osm_lines import is_closed

BBOX = "49.9,5.9,50.1,6.1"
# 3.3 km. 0.01 degrees of latitude is 1112 m.
LINE = [(6.0, 50.0), (6.0, 50.01), (6.0, 50.02), (6.0, 50.03)]
CLOSED = {"access": "no", "foot": "no"}


def points(line):
    return [{"lon": lon, "lat": lat} for lon, lat in line]


def way(id, name="Canyon Trail", line=LINE, **tags):
    tags = {"name": name, "highway": "path", **tags}
    return {"type": "way", "id": id, "tags": tags, "geometry": points(line)}


def relation(*ways, id=77, name="Canyon Trail", **tags):
    """As Overpass sends it: the tags of its ways come apart, without a line."""
    members = [
        {"type": "way", "ref": w["id"], "role": "", "geometry": w["geometry"]}
        for w in ways
    ]
    tags = {"route": "hiking", "name": name, **tags}
    whole = {"type": "relation", "id": id, "tags": tags, "members": members}
    return [whole, *({k: w[k] for k in ("type", "id", "tags")} for w in ways)]


@pytest.fixture
def load(session):
    def load(routes=(), paths=(), official=()):
        """Imports them, and returns the names of all trails there are now."""
        routes = osm.with_way_tags(list(routes))
        elements = osm.with_named_trails(routes, list(paths), BBOX)
        maps = (list(official), BBOX) if official else None
        osm.import_trails(elements, None, session, official=maps)
        found = select(CanonicalRoute).order_by(CanonicalRoute.name)
        found = found.execution_options(populate_existing=True)
        return [route.name for route in session.exec(found).all()]

    return load


@pytest.mark.parametrize(
    "tags,closed",
    [
        ({}, False),
        ({"access": "yes"}, False),
        ({"access": "permit"}, False),
        ({"access": "no"}, True),
        ({"access": "private"}, True),
        ({"access": "yes", "foot": "no"}, True),
        ({"foot": "private"}, True),
        ({"access": "no", "foot": "yes"}, False),
        ({"access": "private", "foot": "designated"}, False),
        ({"access": "private", "foot": "permissive"}, False),
        ({"access": "no", "foot": "permit"}, False),
        ({"motor_vehicle": "no"}, False),
    ],
)
def test_what_is_said_of_hikers_counts_before_the_rest(load, tags, closed):
    assert is_closed(tags) == closed
    assert load(paths=[way(901, **tags)]) == ([] if closed else ["Canyon Trail"])


@pytest.mark.parametrize(
    "route", [relation(way(901, **CLOSED)), relation(way(901), access="private")]
)
def test_a_closed_route_is_not_imported(load, route):
    assert load(route) == []


def test_a_trail_we_have_stays_as_it_is_when_it_closes(session, load, caplog):
    longer = [*LINE, (6.0, 50.04)]
    load(relation(way(901)))
    (trail,) = session.exec(select(CanonicalRoute)).all()
    before = list(to_shape(trail.geometry).coords)
    caplog.set_level(logging.WARNING)
    for _ in range(2):
        assert load(relation(way(901, line=longer, **CLOSED))) == ["Canyon Trail"]
        assert list(to_shape(trail.geometry).coords) == before
    assert f"Canyon Trail (trail {trail.id}) is closed to hikers" in caplog.text


@pytest.mark.parametrize("known_as", ["path", "route"])
def test_a_closed_path_we_have_is_logged(session, load, caplog, known_as):
    if known_as == "path":
        load(paths=[way(901)])
    else:  # Under another id
        load(relation(way(5)))
    caplog.set_level(logging.WARNING)
    assert load(paths=[way(901, **CLOSED)]) == ["Canyon Trail"]
    assert "is closed to hikers" in caplog.text


def test_a_partly_closed_route_is_imported_whole_and_logged(session, load, caplog):
    caplog.set_level(logging.WARNING)
    open_part, closed_part = way(901, line=LINE[:3]), way(902, line=LINE[2:], **CLOSED)
    assert load(relation(open_part, closed_part)) == ["Canyon Trail"]
    (trail,) = session.exec(select(CanonicalRoute)).all()
    assert list(to_shape(trail.geometry).coords) == LINE
    assert "33% of Canyon Trail (77) is closed to hikers" in caplog.text


def test_a_mostly_closed_route_is_not_imported(load):
    open_part, closed_part = way(901, line=LINE[:2]), way(902, line=LINE[1:], **CLOSED)
    assert load(relation(open_part, closed_part)) == []


def test_only_the_open_part_of_a_named_path_is_imported(session, load, caplog):
    caplog.set_level(logging.WARNING)
    parts = way(901, line=LINE[:3]), way(902, line=LINE[2:], **CLOSED)
    for _ in range(2):
        assert load(paths=parts) == ["Canyon Trail"]
    (trail,) = session.exec(select(CanonicalRoute)).all()
    assert list(to_shape(trail.geometry).coords) == LINE[:3]
    assert "left as it is" not in caplog.text


def feature(name, line=LINE, hikers=None):
    about = {"name": name, "sourceoriginator": "USFS", "hikerpedestrian": hikers}
    shape = {"type": "LineString", "coordinates": line}
    return {"type": "Feature", "properties": about, "geometry": shape}


def suggested(session):
    return [row.name for row in session.exec(select(OfficialTrail)).all()]


def test_a_closed_trail_is_not_suggested_from_the_official_map(session, load):
    creek = [(6.05, lat) for _, lat in LINE]
    official = [feature("Canyon"), feature("Creek Trail", creek)]
    load(relation(way(901, **CLOSED)), official=official)
    assert suggested(session) == ["Creek Trail"]


def test_the_tags_of_a_route_s_ways_are_fetched(monkeypatch):
    sent = []

    def overpass(query):
        sent.append(query)
        return [*relation(way(901, **CLOSED)), way(5, hiking="yes")]

    monkeypatch.setattr(osm, "_overpass", overpass)
    route, path = osm.fetch_hiking_routes(BBOX)
    assert route["members"][0]["tags"]["foot"] == "no" and path["id"] == 5
    assert "out tags" in sent[0]
    monkeypatch.setattr(osm, "_overpass", lambda query: None)
    assert osm.fetch_hiking_routes(BBOX) is None


TRACK = {"highway": "track"}


@pytest.mark.parametrize(
    "name,tags",
    [
        ("Cox Drive", {}),
        ("Forest Route 2S20", {}),
        ("5S44B", {}),
        ("Tenmile Grade", {"ref": "4S04"}),
        ("Pine Valley ATV Trail", {}),
        ("Star Lakes OHV Route", {}),
        ("Dry Creek Road", {"motor_vehicle": "yes", "bicycle": "yes"}),
        ("Prospects Road", {"foot": "yes", "ohv": "yes"}),
        ("Rock Canyon Trail", {"motor_vehicle": "yes", "4wd_only": "yes"}),
        ("Old Virginia Road", {"ohv": "designated"}),
        ("Canyon Access", {"4wd_only": "yes"}),
        ("5508", {"foot": "yes", "access": "private"}),
        ("4000A", {"motor_vehicle": "no"}),
        ("NFS Route 1756", {"foot": "yes"}),
        ("FS 9952B", {"foot": "yes"}),
        ("FS 2870-150", {"foot": "yes"}),
    ],
)
def test_roads_for_vehicles_are_not_imported(load, name, tags):
    assert load(paths=[way(901, name, **{**TRACK, **tags})]) == []
    # Unless hikers are meant to use them, or it's a path
    for hiked in ({"foot": "designated"}, {"sac_scale": "hiking"}, {"hiking": "yes"}):
        assert load(paths=[way(901, name, **{**TRACK, **tags, **hiked})]) == [name]


@pytest.mark.parametrize(
    "name", ["8J1 Campsite Spur Trail", "8R5 campsite", "1C5", "Romulus Campsite"]
)
def test_ways_to_a_tent_are_not_imported(load, name):
    assert load(paths=[way(901, name)]) == []


@pytest.mark.parametrize("name", ["Campsite Loop Trail", "Old Campsite Falls", "K2"])
def test_other_short_or_campsite_names_are(load, name):
    assert load(paths=[way(901, name)]) == [name]


@pytest.mark.parametrize(
    "name,tags",
    [
        ("Cox Drive", {"highway": "path"}),
        ("5508", {"highway": "path"}),
        ("5508 Ridge Trail", {}),
        ("Wawona Meadow Loop", {}),
        ("Cattle Mountain Trail", {"ref": "25E207"}),
        ("Moss Canyon Truck Trail", {}),
        ("Sentinel Dome Fire Road", {}),
        ("Old Tioga Road", {}),
        ("Hites Mine Road", {"motor_vehicle": "no"}),
        ("Garnett Ridge Road (4WD)", {"motor_vehicle": "no"}),
        ("Merced Grove Road", {"motor_vehicle": "permit"}),
        ("Carlon Road", {"foot": "yes"}),
        ("Broad Canyon", {}),
        ("Cherry Lake No OHV-ATV", {}),
    ],
)
def test_old_roads_that_people_hike_are_imported(load, name, tags):
    assert load(paths=[way(901, name, **{**TRACK, **tags})]) == [name]


def test_only_mostly_a_road_counts(load):
    path, track = way(901, "Deer Road", LINE[:3]), way(902, "Deer Road", LINE[2:])
    track["tags"]["highway"] = "track"
    assert load(paths=[path, track]) == ["Deer Road"]


def test_roads_on_a_hiking_route_are_imported(session, load):
    road = way(901, "Canyon Road", **TRACK)
    assert load(relation(road, name="Rim to Rim"), [road]) == ["Rim to Rim"]
    # The road by itself wasn't left out either, but is the same trail
    (trail,) = session.exec(select(CanonicalRoute)).all()
    assert trail.aliases == "Canyon Road"


def test_a_road_we_have_stays_as_it_is(session, load, caplog):
    load(paths=[way(901, "Canyon Road")])
    caplog.set_level(logging.WARNING)
    assert load(paths=[way(901, "Canyon Road", **TRACK)]) == ["Canyon Road"]
    assert "is a road or vehicle route" in caplog.text


def test_vehicle_routes_are_not_suggested_from_the_official_map(session, load):
    def at(x, name, hikers=None):
        return feature(name, [(6.01 + x / 100, lat) for _, lat in LINE], hikers)

    official = [
        at(1, "PINECREST OHV 4X4"),
        at(2, "Four Mile Road"),
        at(3, "CHERRY LAKE NO OHV-ATV"),
        at(4, "Deer Camp Road", "Yes"),
        at(5, "Old Wawona Road"),
        at(6, "BEASORE STOCK DRIVE"),
    ]
    load(paths=[way(901)], official=official)
    assert sorted(suggested(session)) == [
        "BEASORE STOCK DRIVE",
        "CHERRY LAKE NO OHV-ATV",
        "Deer Camp Road",
        "Old Wawona Road",
    ]


@pytest.mark.parametrize("hikers,asked", [(None, []), ("Yes", ["Star Lakes"])])
def test_the_ground_of_a_road_is_suggested_only_for_hikers(
    session, load, hikers, asked
):
    road = way(901, "Star Lakes OHV Route", **TRACK)
    load(paths=[road], official=[feature("Star Lakes", hikers=hikers)])
    assert suggested(session) == asked
