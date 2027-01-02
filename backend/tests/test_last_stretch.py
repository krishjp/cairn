"""Hikes whose last stretch to the place they are for has no name on the map."""

import pytest
from sqlmodel import select

from app.models.models import CanonicalRoute
from app.services import osm

TRAIL = [(6.0, 50.0), (6.0, 50.01), (6.0, 50.02)]  # 2.2 km
STRETCH = ((6.0, 50.02), (6.001, 50.021), (6.0, 50.022))


@pytest.fixture(autouse=True)
def known(monkeypatch):
    monkeypatch.setitem(osm.LAST_STRETCHES, 901, ("The Lookout via Rim", STRETCH))


def path(line, id=-901):
    geometry = [{"lon": lon, "lat": lat} for lon, lat in line]
    return {
        "type": "way",
        "id": id,
        "tags": {"name": "Rim Trail", "highway": "path"},
        "geometry": geometry,
    }


def named_path(line):
    """As imports put together the paths that have one name."""
    return {
        "type": "relation",
        "id": -901,
        "tags": {"name": "Rim Trail"},
        "members": [{**path(line, 901), "ref": 901, "role": ""}],
    }


@pytest.mark.parametrize("id", [901, -901])
def test_a_trail_goes_on_to_its_place(id):
    line = list(osm.osm_element_to_line(path(TRAIL, id)).coords)
    assert line == [*TRAIL, *STRETCH[1:]]


def test_from_its_end_whichever_way_it_is_mapped():
    line = list(osm.osm_element_to_line(path(TRAIL[::-1])).coords)
    assert line == [*TRAIL, *STRETCH[1:]][::-1]


def test_not_when_it_ends_elsewhere_or_is_another_trail():
    shorter = TRAIL[:2]
    assert list(osm.osm_element_to_line(path(shorter)).coords) == shorter
    there = [*TRAIL, *STRETCH[1:]]  # The map has all of it by now
    assert list(osm.osm_element_to_line(path(there)).coords) == there
    assert list(osm.osm_element_to_line(path(TRAIL, 902)).coords) == TRAIL


def test_an_import_lengthens_a_trail_we_have_and_keeps_it_so(session, monkeypatch):
    known = osm.LAST_STRETCHES.pop(901)
    osm.import_trails([named_path(TRAIL)], None, session)
    before = session.exec(select(CanonicalRoute)).one()
    id, length = before.id, before.length_m
    monkeypatch.setitem(osm.LAST_STRETCHES, 901, known)
    for _ in range(2):  # The same when imported again
        osm.import_trails([named_path(TRAIL)], None, session)
        trail = session.exec(select(CanonicalRoute)).one()
        assert (trail.id, trail.name) == (id, "Rim Trail")
        assert trail.length_m == pytest.approx(length + 264, abs=5)
        assert trail.aliases == "The Lookout via Rim"


def test_each_is_a_line_of_its_own():
    for name, points in osm.LAST_STRETCHES.values():
        assert name and len(points) > 1 and points[0] != points[-1]
