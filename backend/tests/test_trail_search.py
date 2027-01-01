"""Searching for trails by names that aren't exact."""

import pytest
from geoalchemy2.shape import from_shape
from shapely.geometry import LineString
from sqlmodel import delete, func, select

from app.api.v1.endpoints import routes
from app.models.models import CanonicalRoute, TrailPoint, TrailSearch, TrailWord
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


def add_trail(session, name, *points, at=(-100, 40), **fields):
    (lon, lat) = at
    line = from_shape(LineString([(lon, lat), (lon, lat + 0.01)]), srid=4326)
    trail = CanonicalRoute(name=name, geometry=line, **fields)
    session.add(trail)
    session.flush()
    session.add_all(
        TrailPoint(route_id=trail.id, name=point, kind=kind, distance_m=number * 100)
        for number, (point, kind) in enumerate(points)
    )
    session.flush()
    return trail


@pytest.fixture
def lookout(session):
    """Trails to the Top of the World, and others that are only called a bit like it."""
    top = ("Top of the World", "viewpoint")
    laguna = {"at": (-117.76, 33.55), "town": "Laguna Beach"}
    add_trail(session, "West Ridge Trail", top, **laguna, article_views=5)
    add_trail(session, "Canyon Acres Trail", top, **laguna)
    add_trail(session, "Lost World Trail", article_views=900)
    sign, turn = (
        ("Top of the World", "guidepost"),
        ("Top of the World junction", "junction"),
    )
    add_trail(session, "High Note Trail", sign, turn, article_views=900)


def places_matched(client, query):
    res = client.get(f"{API}/routes/search", params={"q": query}).json()
    return {r["name"]: r["matched_place"] for r in res}


def test_trails_are_found_by_a_place_along_them(client, lookout):
    there = ["West Ridge Trail", "Canyon Acres Trail"]
    for query in ("Top of the World", "top of the world trail"):
        assert found(client, query) == [*there, "Lost World Trail"], query
    for query in ("top of the world laguna beach", "Top of the World, Laguna"):
        assert found(client, query) == there, query
    # Mistyped, and only the words that matter
    assert set(there) <= set(found(client, "top of the wrold"))


def test_the_place_that_matched_is_named(client, lookout):
    assert places_matched(client, "top of the world") == {
        "West Ridge Trail": "Top of the World",
        "Canyon Acres Trail": "Top of the World",
        "Lost World Trail": None,
    }
    assert places_matched(client, "west ridge") == {"West Ridge Trail": None}
    assert places_matched(client, "laguna beach") == {
        "West Ridge Trail": None,
        "Canyon Acres Trail": None,
    }


def test_the_likeliest_of_its_places_is_named(client, session):
    add_trail(
        session,
        "Loop Trail",
        ("Eagle Rock", "peak"),
        ("Rainbow Falls Overlook", "viewpoint"),
        ("Rainbow Falls", "waterfall"),
    )
    assert places_matched(client, "rainbow falls") == {"Loop Trail": "Rainbow Falls"}
    assert places_matched(client, "rainbow") == {"Loop Trail": "Rainbow Falls Overlook"}
    assert places_matched(client, "loop rainbow falls") == {
        "Loop Trail": "Rainbow Falls Overlook"
    }


@pytest.mark.parametrize(
    "kind, is_found",
    [
        ("peak", True),
        ("viewpoint", True),
        ("waterfall", True),
        ("pass", True),
        ("trailhead", False),
        ("junction", False),
        ("guidepost", False),
    ],
)
def test_only_places_people_go_to_count(client, session, kind, is_found):
    assert (kind in trail_search.POINT_KINDS) == is_found
    add_trail(session, "Long Way", ("Zebra Spot", kind))
    assert found(client, "zebra spot") == (["Long Way"] if is_found else [])


def test_its_own_name_comes_before_what_a_trail_passes(client, session):
    add_trail(session, "Ridge Trail", ("Mount Baldy", "peak"), article_views=9000)
    add_trail(session, "Baldy Bowl Trail")
    add_trail(session, "Mount Baldy Road")
    add_trail(session, "Old Baldyview Path")
    add_trail(session, "Valley Trail", ("North Baldy", "peak"), article_views=9999)
    assert found(client, "mt baldy") == [
        "Baldy Bowl Trail",
        "Mount Baldy Road",
        "Old Baldyview Path",
        "Ridge Trail",
        "Valley Trail",
    ]


def test_the_top_of_something_with_its_own_trail(client, session):
    add_trail(session, "Valley Trail", ("Half Dome", "peak"), article_views=9999)
    add_trail(session, "Half Dome Trail")
    order = ["Half Dome Trail", "Valley Trail"]
    assert found(client, "top of half dome") == order
    assert found(client, "top hikes half dome") == order


def test_the_index_follows_the_places_along_a_trail(client, session):
    trail = add_trail(session, "Long Way")
    other = add_trail(session, "Short Way")
    assert found(client, "zebra falls") == []
    point = TrailPoint(
        route_id=trail.id, name="Zebra Falls", kind="waterfall", distance_m=5
    )
    session.add(point)
    session.flush()
    assert found(client, "zebra falls") == ["Long Way"]
    assert found(client, "zerba falls") == ["Long Way"]
    point.name = "Gnu Falls"
    session.flush()
    assert found(client, "zebra falls") == []
    assert found(client, "gnu falls") == ["Long Way"]
    # When two trails are put together
    point.route_id = other.id
    session.flush()
    assert found(client, "gnu falls") == ["Short Way"]
    point.kind = "junction"
    session.flush()
    assert found(client, "gnu falls") == []
    point.kind = "peak"
    session.flush()
    assert found(client, "gnu falls") == ["Short Way"]
    session.delete(point)
    session.flush()
    assert found(client, "gnu falls") == []


def test_a_changed_trail_keeps_its_places(client, session):
    trail = add_trail(session, "Long Way", ("Zebra Falls", "waterfall"))
    trail.name = "Longer Way"
    session.flush()
    assert found(client, "zebra falls") == ["Longer Way"]
    trail.is_inactive = True
    session.flush()
    assert found(client, "zebra falls") == []
    # Imports replace the places of hidden trails too
    session.execute(delete(TrailPoint).where(TrailPoint.route_id == trail.id))
    session.add_all(
        TrailPoint(route_id=trail.id, name=name, kind="pass", distance_m=at)
        for at, name in enumerate(["Gnu Pass", "Yak Pass", "Gnu Pass"])
    )
    session.flush()
    trail.is_inactive = False
    session.flush()
    assert found(client, "zebra falls") == []
    assert found(client, "yak pass") == ["Longer Way"]
    kept = session.exec(select(TrailSearch.points)).one()
    assert kept.split("\n") == ["", " gnu pass ", " yak pass ", ""]


def test_a_place_passed_by_a_trail_is_not_a_mistyped_park(client, session):
    for _ in range(5):
        add_trail(session, "Any Trail", area="Zionn Park")
    park = {"Zionn Park"}
    res = client.get(f"{API}/routes/places", params={"q": "zoinn"}).json()
    assert {p["name"] for p in res} == park
    add_trail(session, "Long Way", ("Zoinn", "peak"))
    assert client.get(f"{API}/routes/places", params={"q": "zoinn"}).json() == []


def test_a_place_written_as_one_word(client, session):
    add_trail(session, "Bridal Veil Falls Trail")
    add_trail(session, "Valley Loop", ("Bridalveil Falls", "waterfall"))
    both = ["Bridal Veil Falls Trail", "Valley Loop"]
    assert found(client, "bridalveil falls") == both
    assert found(client, "bridalveil") == both
    add_trail(session, "Bridalveil Path")
    assert found(client, "bridalveil") == ["Bridalveil Path", "Valley Loop"]
