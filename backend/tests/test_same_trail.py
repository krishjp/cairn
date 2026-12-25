"""Trails that OpenStreetMap has more than once, or starts to list another way."""

import pytest
from sqlmodel import select

from app.models.models import CanonicalRoute, TrailApproach
from app.services import osm

# 0.01 degrees of latitude is 1112 m
RIM = [(6.0, 50.0), (6.0, 50.01), (6.0, 50.02), (6.0, 50.03), (6.0, 50.04)]
SUMMIT = [(6.0, 50.04), (6.0, 50.05)]


def points(line):
    return [{"lon": lon, "lat": lat} for lon, lat in line]


def way(id, name, line):
    tags = {"name": name, "highway": "path"}
    return {"type": "way", "id": id, "tags": tags, "geometry": points(line)}


def relation(id, name, line, ref=1):
    member = {"type": "way", "ref": ref, "role": "", "geometry": points(line)}
    return {"type": "relation", "id": id, "tags": {"name": name}, "members": [member]}


@pytest.fixture
def load(session):
    def load(*elements):
        """Imports them, and returns every trail there is now by its OSM id."""
        osm.import_trails(list(elements), None, session)
        query = select(CanonicalRoute).execution_options(populate_existing=True)
        return {route.osm_id: route for route in session.exec(query).all()}

    return load


@pytest.mark.parametrize("name", ["Rim Trail", "The Rim"])
@pytest.mark.parametrize("line", [RIM, RIM[::-1], [*RIM, (6.0, 50.045)]])
def test_a_path_that_becomes_a_hiking_route_stays_one_trail(load, name, line):
    old = load(way(901, "Rim Trail", RIM))[901].id
    trails = load(relation(77, name, line))
    assert {id: t.id for id, t in trails.items()} == {77: old}
    assert trails[77].name == name
    # From then on it is known by its new id
    assert {id: t.id for id, t in load(relation(77, name, line)).items()} == {77: old}


def test_a_route_and_its_paths_with_nearly_the_same_name_are_one_trail(load):
    both = [relation(77, "Rim", RIM), relation(-901, "Rim Trail", RIM, ref=901)]
    for _ in range(2):  # The same when imported again
        (trail,) = load(*both).values()
        assert (trail.osm_id, trail.name, trail.aliases) == (77, "Rim", "Rim Trail")


def test_a_space_in_a_name_does_not_make_another_trail(load):
    # Rocky Mountain's Flattop Mountain Trail is also a route called Flat Top Mountain
    old = load(way(901, "Flattop Trail", RIM))[901].id
    longer = relation(77, "Flat Top Trail", [*RIM, (6.0, 50.045)])
    for _ in range(2):  # The same when imported again
        (trail,) = load(longer, way(901, "Flattop Trail", RIM)).values()
        assert (trail.osm_id, trail.id, trail.aliases) == (77, old, "Flattop Trail")


def test_the_same_path_under_another_name_keeps_the_name_it_has(load):
    load(way(901, "Rim Trail", RIM))
    (trail,) = load(
        relation(77, "Rim Trail--Valley Trail", RIM), way(901, "Rim Trail", RIM)
    ).values()
    assert (trail.osm_id, trail.name) == (901, "Rim Trail")
    assert trail.aliases == "Rim Trail--Valley Trail"  # So that search finds it


@pytest.mark.parametrize(
    "name,line",
    [
        ("Long Trail", [*RIM, (6.0, 50.043)]),  # 93% of it is the Rim Trail
        ("Rim Trail", [*RIM, (6.0, 50.06)]),  # Two thirds
        ("Rim Trail", [(6.001, lat) for _, lat in RIM]),  # 71 m to the side
        ("Rim Trail", RIM[:3]),
    ],
)
def test_other_trails_along_it_stay_apart(load, name, line):
    assert set(load(way(901, "Rim Trail", RIM), relation(77, name, line))) == {77, 901}


def test_a_section_is_not_taken_for_a_trail(session, load):
    trail = load(way(901, "Rim Trail", RIM))[901]
    osm.get_or_create_section(trail.id, 0, 2224, "Rim Start", session)
    session.commit()
    assert set(load(relation(77, "Rim Start", RIM[:3]))) == {None, 77, 901}


@pytest.mark.parametrize("lead_id", [6014581, 14326789, -14326789])
def test_a_hike_finds_the_trail_leading_to_it_under_any_id(
    load, session, monkeypatch, lead_id
):
    known = osm.APPROACHES[14326868][0]
    monkeypatch.setitem(osm.APPROACHES, 14326868, (known, RIM[2]))
    lead = relation(lead_id, "West Rim Trail", RIM, ref=14326789)
    whole = [*RIM[2:], SUMMIT[1]]
    trails = load(
        relation(77, "Summit Trail--West Rim Trail", whole),
        relation(-14326868, "Summit Trail", SUMMIT, ref=14326868),
        lead,
    )
    assert set(trails) == {lead_id, -14326868}
    summit = trails[-14326868]
    assert summit.length_m == pytest.approx(3337, abs=5)
    assert summit.aliases == "Summit Trail--West Rim Trail"
    # Mapped as a hiking route, still only from where it turns off
    again = load(relation(88, "Summit Trail", SUMMIT, ref=14326868), lead)
    assert again[88].id == summit.id and set(again) == {lead_id, 88}
    assert again[88].length_m == pytest.approx(3337, abs=5)
    assert session.get(TrailApproach, summit.id).status == "joined"


def test_a_path_that_becomes_part_of_a_longer_route_of_its_name_grows(load):
    # Tolmie Peak Trail's only named path was the last 58% of the hiking route
    old = load(way(901, "Rim Trail", RIM[2:]))[901].id
    whole = relation(77, "Rim Trail", RIM[:3], ref=900)
    whole["members"] += relation(77, "Rim Trail", RIM[2:], ref=901)["members"]
    for _ in range(2):  # The same when imported again
        ((osm_id, trail),) = load(whole).items()
        assert (osm_id, trail.id) == (77, old)
        assert trail.length_m == pytest.approx(4448, rel=0.01)


def test_two_routes_of_one_name_that_share_a_path_stay_two(load):
    shared, west = [(6.0, 50.0), (6.0, 50.01)], [(6.0, 50.01), (5.94, 50.01)]
    east = [(6.0, 50.01), (6.09, 50.01)]
    both = []
    for id, line in ((77, west), (78, east)):
        both.append(relation(id, "Rim Trail", shared, ref=901))
        both[-1]["members"] += relation(id, "Rim Trail", line, ref=id)["members"]
    old = load(way(901, "Rim Trail", shared))[901].id
    for _ in range(2):
        trails = load(*both)
        assert set(trails) == {77, 78} and trails[77].id == old
