"""Searching for trails by names that aren't exact."""

import pytest
from geoalchemy2.shape import from_shape
from shapely.geometry import LineString

from app.models.models import CanonicalRoute
from app.services import trail_search
from app.services.trail_search import key_words

API = "/api/v1"


@pytest.fixture
def trails(session):
    for number, (name, area) in enumerate(
        [
            ("Mt. Baldy Road", None),
            ("Baldy Bowl Trail", "Angeles National Forest"),
            ("Old Mount Baldy Trail", None),
            ("Devil's Backbone", "Angeles National Forest"),
            ("Half Dome Trail", "Yosemite National Park"),
            ("Balanced Rock Trail", None),
        ]
    ):
        line = LineString([(-100 - number, 40), (-100 - number, 40.01)])
        session.add(
            CanonicalRoute(name=name, area=area, geometry=from_shape(line, srid=4326))
        )
    session.flush()


def found(client, query):
    res = client.get(f"{API}/routes/search", params={"q": query}).json()
    return [r["name"] for r in res]


def test_short_and_common_words():
    assert key_words("Mt. Baldy trail") == ["baldy"]
    assert key_words("Devil's  Backbone") == ["devils", "backbone"]
    assert key_words("the trail") == ["the", "trail"]
    assert key_words("%") == []


def test_every_trail_with_the_word_is_found(client, trails):
    for query in ("mt baldy", "mount baldy trail", "Baldy"):
        assert set(found(client, query)) == {
            "Mt. Baldy Road",
            "Baldy Bowl Trail",
            "Old Mount Baldy Trail",
        }


def test_a_mistake_is_forgiven(client, trails):
    assert found(client, "half dom") == ["Half Dome Trail"]
    assert found(client, "devils backbnoe") == ["Devil's Backbone"]


def test_one_wrong_letter_in_a_short_word(client, trails):
    for query in ("balby", "bldy", "abldy"):
        assert "Baldy" in found(client, query)[0], query


def test_a_name_with_its_park(client, trails):
    assert found(client, "baldy angeles") == ["Baldy Bowl Trail"]


def test_something_else_is_not_found(client, trails):
    assert found(client, "zzzz") == []
    assert found(client, "%") == []


def test_a_very_long_word_is_not_looked_into(client, trails, monkeypatch):
    looked_into = []
    one_off = trail_search._one_off
    monkeypatch.setattr(
        trail_search, "_one_off", lambda w: looked_into.append(w) or one_off(w)
    )
    assert found(client, "a" * 5000) == []
    assert client.get(f"{API}/routes/places", params={"q": "a" * 5000}).json() == []
    assert not looked_into
    assert "Baldy" in found(client, "balby")[0] and looked_into
