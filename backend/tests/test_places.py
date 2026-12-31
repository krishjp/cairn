"""Searching by place, what is popular there, and the map of all trails."""

import gzip
from threading import Event

from unittest.mock import Mock

import pytest
from geoalchemy2.shape import from_shape
from shapely.geometry import LineString

from app import add_article_views, add_places
from app.models.models import CanonicalRoute
from app.services import places

API = "/api/v1/routes"
ZION = "Zion National Park"


def add(session, name, lon=-113.0, lat=37.25, **fields):
    line = from_shape(LineString([(lon, lat), (lon + 0.01, lat + 0.01)]), srid=4326)
    trail = CanonicalRoute(name=name, geometry=line, length_m=1400, **fields)
    session.add(trail)
    session.flush()
    return trail


@pytest.fixture
def zion(session):
    add(session, "Angels Landing Trail", area=ZION, region="Utah", article_views=9000)
    add(session, "Watchman Trail", area=ZION, region="Utah", article_views=300)
    add(session, "Angels Landing via West Rim", area=ZION, article_views=9000)
    add(session, "Sand Bench Trail", area=ZION, region="Utah")
    add(session, "Pa'rus Trail", area=ZION, region="Utah", images=[{"url": "x"}])
    add(session, "Zion Narrows", region="Utah", article_views=5000)
    add(session, "Old Zion Road", area=ZION, is_inactive=True)
    add(session, "Beehive Trail", lon=-68.2, lat=44.3, region="Maine")


def names(client, query):
    res = client.get(f"{API}/search", params={"q": query})
    return [trail["name"] for trail in res.json()]


def found_places(client, query):
    res = client.get(f"{API}/places", params={"q": query}).json()
    return [(place["kind"], place["name"], place["detail"]) for place in res]


@pytest.mark.parametrize("query", ["zion", "Popular hikes in Zion", ZION])
def test_a_park_lists_its_popular_trails_first(client, zion, query):
    found = names(client, query)
    popular = ["Angels Landing Trail", "Watchman Trail", "Pa'rus Trail"]
    assert [name for name in found if name in popular] == popular
    # The same hike from farther away comes after the ones of its own
    assert found.index("Angels Landing via West Rim") > found.index("Watchman Trail")
    assert "Old Zion Road" not in found and "Beehive Trail" not in found


def test_a_trail_named_after_the_park_is_among_them(client, zion):
    assert names(client, "zion")[:2] == ["Angels Landing Trail", "Zion Narrows"]


def test_a_trails_own_name_still_comes_first(client, zion):
    assert names(client, "watchman")[0] == "Watchman Trail"
    assert names(client, "sand bench trail")[0] == "Sand Bench Trail"


def test_a_state_and_a_town_list_the_trails_there(client, zion):
    assert names(client, "utah")[0] == "Angels Landing Trail"
    # A town beside the park
    assert names(client, "springdale")[0] == "Angels Landing Trail"
    assert names(client, "bar harbor") == ["Beehive Trail"]


def test_places_have_the_part_of_the_map_to_show(client, zion):
    park = client.get(f"{API}/places", params={"q": "zion"}).json()[0]
    assert (park["kind"], park["name"], park["trail_count"]) == ("park", ZION, 5)
    west, south, east, north = park["bounds"]
    assert west <= -113.0 <= east and south <= 37.25 <= north


def test_places_are_found_by_part_of_a_name_and_with_a_mistake(client, zion):
    assert ("park", ZION, None) in found_places(client, "zio")
    assert ("park", ZION, None) in found_places(client, "zoin")
    assert found_places(client, "utah")[0] == ("state", "Utah", None)
    assert found_places(client, "moab ut")[0] == ("town", "Moab", "Utah")
    assert found_places(client, "%") == []
    assert found_places(client, "") == []


def test_the_town_with_trails_comes_before_larger_ones(client, zion):
    assert found_places(client, "springdale")[0] == ("town", "Springdale", "Utah")


def test_towns_without_trails(client, zion):
    # In the way of a park, but something to look at when it is all there is
    assert found_places(client, "zion") == [("park", ZION, None)]
    assert found_places(client, "denver")[0] == ("town", "Denver", "Colorado")


def wait_until_read():
    with places._reading:
        pass


def test_nobody_waits_while_trails_are_read_again(session, zion, monkeypatch):
    before = places.all_trails(session)
    monkeypatch.setattr(places, "KEPT_S", 0)
    go_on = Event()
    read = places._read
    monkeypatch.setattr(places, "_read", lambda s: go_on.wait(10) and read(s))
    assert places.all_trails(session) is before
    assert places.all_trails(session) is before  # And they are read once
    go_on.set()
    wait_until_read()
    assert places._known[1] is not before


def test_trails_that_cant_be_read_again_leave_the_old_ones(session, zion, monkeypatch):
    before = places.all_trails(session)
    monkeypatch.setattr(places, "KEPT_S", 0)

    def fails(_):
        raise RuntimeError("the database is gone")

    monkeypatch.setattr(places, "_read", fails)
    for _ in range(2):
        assert places.all_trails(session) is before
        wait_until_read()


def test_the_server_reads_them_as_it_starts(session):
    places.read_ahead(session.get_bind().engine)
    wait_until_read()
    assert places._known


def test_trails_in_view(client, zion):
    def view(west, south, east, north):
        box = {"west": west, "south": south, "east": east, "north": north}
        return client.get(f"{API}/in-view", params=box)

    found = view(-113.1, 37.2, -112.9, 37.3).json()
    assert found["total"] == 6
    assert found["trails"][0]["name"] == "Angels Landing Trail"
    assert len(found["trails"]) == 6
    assert view(0, 0, 1, 1).json() == {"total": 0, "trails": []}
    assert view(-200, 0, 1, 1).status_code == 422


def test_map_tiles(client, zion):
    lines = client.get(f"{API}/tiles/8/47/99")
    assert lines.status_code == 200
    assert lines.headers["content-encoding"] == "gzip"
    assert b"Watchman Trail" in lines.content
    assert b"Old Zion Road" not in lines.content
    dots = client.get(f"{API}/tiles/4/2/6").content
    assert b"starts" in dots and b"Watchman" not in dots
    assert client.get(f"{API}/tiles/8/0/0").content == b""
    assert client.get(f"{API}/tiles/1/2/0").status_code == 404
    assert client.get(f"{API}/tiles/15/0/0").status_code == 422


def test_towns_file():
    assert len(places._towns()) > 20_000
    with gzip.open(places.TOWNS, "rt", encoding="utf-8") as file:
        assert all(line.count("\t") == 4 for line in file)


def test_article_views(session, monkeypatch):
    famous = add(session, "Angel's Landing Trail")
    longer = add(session, "Angel's Landing Trail via West Rim")
    elsewhere = add(session, "Angel's Landing", lon=-100.0)
    town = add(session, "Springdale Trail")
    known = add(session, "Counted Trail", article_views=7)

    def ask(params):
        titles = params["titles"].split("|")
        assert "Counted" not in titles
        spots = {"Angels Landing": "landmark", "Springdale": "city"}
        pages = [
            {
                "title": title,
                "coordinates": [{"lon": -113.0, "lat": 37.25, "type": kind}],
                "pageviews": {"1": 100, "2": None, "3": 20},
            }
            for title, kind in spots.items()
        ]
        redirects = [{"from": "Angel's Landing", "to": "Angels Landing"}]
        missing = [{"title": "Springdale Trail", "missing": True}]
        return {"query": {"redirects": redirects, "pages": pages + missing}}

    monkeypatch.setattr(add_article_views, "_ask", ask)
    monkeypatch.setattr(session, "commit", session.flush)
    assert add_article_views.add_article_views(session, only_new=True)
    trails = (famous, longer, elsewhere, town, known)
    for trail in trails:
        session.refresh(trail)
    assert [trail.article_views for trail in trails] == [60, 60, 0, 0, 7]


def test_a_trail_beside_another_is_in_the_same_town(session, monkeypatch):
    asked = []

    def look_up(lat, lon):
        asked.append(round(lon, 3))
        return "Springdale", "Utah"

    monkeypatch.setattr(add_places, "look_up", look_up)
    monkeypatch.setattr(add_places, "PAUSE_S", 0)
    monkeypatch.setattr(session, "commit", session.flush)
    # The last is close to the second, but not to the one that was looked up
    starts = (-113.0, -113.2, -113.007, -113.014)
    trails = [add(session, str(lon), lon=lon) for lon in starts]
    assert add_places.add_places(session)
    assert asked == [-113.0, -113.2, -113.014]
    assert {(t.town, t.region) for t in trails} == {("Springdale", "Utah")}


def test_an_error_is_not_an_article_nobody_reads(session, monkeypatch):
    trail = add(session, "Angel's Landing Trail")
    answer = Mock(status_code=200, headers={})
    answer.json.return_value = {"error": {"code": "internal", "info": "Try later"}}
    monkeypatch.setattr(add_article_views.requests, "get", lambda *_, **__: answer)
    monkeypatch.setattr(add_article_views, "PAUSE_S", 0)
    monkeypatch.setattr(session, "commit", session.flush)
    assert add_article_views.add_article_views(session, only_new=True) is False
    session.refresh(trail)
    assert trail.article_views is None
