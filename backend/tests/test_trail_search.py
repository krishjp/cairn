"""Searching for trails by names that aren't exact."""

import pytest
from geoalchemy2.shape import from_shape
from shapely.geometry import LineString
from sqlmodel import func, select

from app.api.v1.endpoints import routes
from app.models.models import CanonicalRoute, TrailSearch, TrailWord
from app.services import trail_search
from app.services.trail_search import key_words, plain_words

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


def test_no_guesses_when_the_words_are_there(client, session, trails):
    line = from_shape(LineString([(-64, 48), (-64, 48.01)]), srid=4326)
    session.add(CanonicalRoute(name="De Haldimand à home pool", geometry=line))
    session.flush()
    assert found(client, "half dome") == ["Half Dome Trail"]
    assert found(client, "dome yosemite") == ["Half Dome Trail"]
    # No trail has these, so they may be mistakes
    assert "Half Dome Trail" in found(client, "half dmoe")


def test_sections_that_are_not_found_do_not_stop_guesses(client, session):
    line = from_shape(LineString([(-64, 48), (-64, 48.01)]), srid=4326)
    closed = CanonicalRoute(name="Old Way", geometry=line, is_inactive=True)
    whole = CanonicalRoute(name="Gorge Trail", geometry=line, area="Fern Park")
    session.add_all([closed, whole, CanonicalRoute(name="Ferm Steps", geometry=line)])
    session.flush()
    # One of a trail out of use, and one that only has the words by its place
    for name, parent in (("Fern Steps", closed), ("Upper Steps", whole)):
        session.add(
            CanonicalRoute(
                name=name, area=parent.area, geometry=line, parent_id=parent.id
            )
        )
    session.flush()
    assert found(client, "fern steps") == ["Ferm Steps"]
    assert found(client, "fernsteps") == []


def test_one_wrong_letter_in_a_short_word(client, trails):
    for query in ("balby", "bldy", "abldy"):
        assert "Baldy" in found(client, query)[0], query


def test_two_words_written_as_one(client, trails):
    assert found(client, "halfdome") == ["Half Dome Trail"]
    assert found(client, "halfdome yosemite") == ["Half Dome Trail"]
    long = "best hikes near the halfdome in yosemite"
    assert found(client, long) == ["Half Dome Trail"]
    assert found(client, long.replace("yosemite", "angeles")) == []
    # Both are words here, but no trail has them together
    assert found(client, "domerock") == []


def test_mountain_tells_two_places_apart(client, session):
    line = from_shape(LineString([(-100, 40), (-100, 40.01)]), srid=4326)
    for name, views in (
        ("Echo Lake Trail", 900),
        ("Old Echo Mountain Trail", 0),
        ("Echo Peak Trail", 500),
    ):
        session.add(CanonicalRoute(name=name, geometry=line, article_views=views))
    session.flush()
    order = ["Old Echo Mountain Trail", "Echo Lake Trail", "Echo Peak Trail"]
    assert found(client, "echo mountain") == found(client, "Echo Mtn") == order
    assert found(client, "echo")[0] == "Echo Lake Trail"


def test_results_say_where_they_are(client, session):
    line = from_shape(LineString([(-100, 40), (-101, 40.5)]), srid=4326)
    session.add(CanonicalRoute(name="Quarry", region="Kansas", geometry=line))
    session.flush()
    [trail] = client.get(f"{API}/routes/search", params={"q": "quarry"}).json()
    assert trail["region"] == "Kansas" and trail["area"] is None
    assert trail["start"] == [-100, 40]
    assert trail["bounds"] == [-101, 40, -100, 40.5]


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


@pytest.mark.parametrize(
    "name",
    [
        "Mt. Baldy",
        "Devil's  Backbone (North)",
        "Mauna \u02bbIki",
        "Sentier P\u00e8re-Jacques",
        "Sentier Pe\u0300re-Jacques",
        "Lk 22 / Big_Cyn Tr #4097",
        "\u0141\u00f3d\u017a \u00c9TUDE",
        "H\u1ed3 Ba B\u1ec3",
        "Stra\u00dfe",
        "St. Mary\u2019s",
        "\u8fbe\u6797 Trl",
    ],
)
def test_the_database_writes_words_as_searches_do(session, name):
    """Else a trail couldn't be found by its own name."""
    stored = session.scalar(select(func.plain_text(name)))
    assert stored.split() == plain_words(name)


def test_the_index_follows_the_trail(client, session, trails):
    trail = session.exec(
        select(CanonicalRoute).where(CanonicalRoute.name == "Half Dome Trail")
    ).one()
    trail.name = "Tis-sa-ack"
    session.flush()
    assert found(client, "half dome") == []
    assert found(client, "tis sa ack") == ["Tis-sa-ack"]
    trail.aliases = "Half Dome\nCables Route"
    session.flush()
    assert found(client, "cabels route") == ["Tis-sa-ack"]
    trail.is_inactive = True
    session.flush()
    assert found(client, "cables") == []
    trail.is_inactive = False
    session.flush()
    assert found(client, "cables") == ["Tis-sa-ack"]
    id = trail.id
    session.delete(trail)
    session.flush()
    assert not session.get(TrailSearch, id)


def test_each_word_is_kept_once(session, trails):
    words = session.exec(select(TrailWord.word)).all()
    assert words.count("baldy") == 1 and "angeles" in words


def test_the_known_trails_come_first(client, session):
    line = from_shape(LineString([(-100, 40), (-100, 40.01)]), srid=4326)
    for name, views in {
        "Aspen Baldy Trail via Creek Road": 900,
        "Broadway to Mt. Baldy": 0,
        "Zeta Baldy Trail": 0,
        "Baldy Bowl Trail": 500,
    }.items():
        session.add(CanonicalRoute(name=name, geometry=line, article_views=views))
    session.flush()
    assert found(client, "mt baldy") == [
        "Baldy Bowl Trail",
        "Broadway to Mt. Baldy",
        "Zeta Baldy Trail",
        "Aspen Baldy Trail via Creek Road",
    ]


def test_hidden_sections_take_no_place(client, session, monkeypatch):
    monkeypatch.setattr(routes, "MAX_SEARCH_RESULTS", 1)
    line = from_shape(LineString([(-100, 40), (-100, 40.01)]), srid=4326)
    hidden = CanonicalRoute(name="Quarry", geometry=line, is_inactive=True)
    shown = CanonicalRoute(name="Pond", geometry=line)
    session.add_all([hidden, shown])
    session.flush()
    for parent, name in ((hidden, "Fern Steps"), (shown, "Fern Steps Upper")):
        section = CanonicalRoute(
            name=name, geometry=line, parent_id=parent.id, start_m=0, end_m=900
        )
        session.add(section)
    session.flush()
    assert found(client, "fern steps") == ["Fern Steps Upper"]


def test_an_alias_does_not_make_it_a_way_there(client, session):
    line = from_shape(LineString([(-100, 40), (-100, 40.01)]), srid=4326)
    for name, aliases, views in (
        ("Zed Dome", "Zed Dome via Cables", 500),
        ("Ash Dome", None, 0),
        ("Top Dome via Ferrata", None, 300),
        ("Big Dome via Creek Trail", None, 900),
    ):
        session.add(
            CanonicalRoute(
                name=name, aliases=aliases, geometry=line, article_views=views
            )
        )
    session.flush()
    order = ["Zed Dome", "Top Dome via Ferrata", "Ash Dome", "Big Dome via Creek Trail"]
    assert found(client, "dome") == order
