"""A hike's own page, opened from its review or the feed."""

import math
import uuid
from datetime import datetime

import pytest
from geoalchemy2.shape import from_shape
from shapely.geometry import LineString
from sqlalchemy import text

from app.models.models import (
    Activity,
    CanonicalRoute,
    Follow,
    User,
    UserRouteRating,
    day_of,
)
from tests.conftest import add_hike

API = "/api/v1"
# North along the trail, about 1.1 km. 0.001 degrees is about 111 m.
TRAIL = [(5.0, 5.0), (5.0, 5.01)]
ON_TRAIL = [(5.0, 5.0 + i / 1000) for i in range(11)]
HOME = (5.02, 4.98)


def add_person(session, name, **fields):
    person = User(display_name=name, username=f"map_{name.lower()}", **fields)
    session.add(person)
    session.flush()
    return person


@pytest.fixture
def me(session):
    return add_person(session, "Me")


@pytest.fixture
def friend(session, me):
    friend = add_person(session, "Friend", is_private=True)
    session.add(Follow(follower_id=me.id, followed_id=friend.id, status="accepted"))
    return friend


@pytest.fixture
def trail(session):
    route = CanonicalRoute(name="Map Trail", geometry=from_shape(LineString(TRAIL)))
    session.add(route)
    session.flush()
    return route


def review(session, person, trail, points=ON_TRAIL, **fields):
    session.add(
        UserRouteRating(
            user_id=person.id,
            canonical_route_id=trail.id,
            rating_score=7,
            public_comment="Good",
            is_private=person.is_private,
            last_ranked_at=datetime(2026, 5, 2),
        )
    )
    line = from_shape(LineString(points), 4326) if points else None
    fields = {"source": "gpx", "start_date": datetime(2026, 5, 1), **fields}
    hike = Activity(
        user_id=person.id, canonical_route_id=trail.id, raw_polyline=line, **fields
    )
    session.add(hike)
    session.commit()
    return hike


def reviews(client, trail, which="friends"):
    """The page each review opens, by who wrote it."""
    found = client.get(f"{API}/ranking/route/{trail.id}").json()["reviews"][which]
    # A reviewer's id, to open their page. Nothing else about their account
    assert all("email" not in r and r["user_id"] for r in found)
    return {r["user"]: r["activity_id"] for r in found}


def open_hike(client, hike):
    return client.get(f"{API}/activities/{hike.id}")


def test_a_friends_hike_opens_on_a_map(client, session, friend, trail):
    hike = review(session, friend, trail, moving_time=1200, distance=1106)
    assert reviews(client, trail) == {"Friend": str(hike.id)}
    body = open_hike(client, hike).json()
    assert (body["hiker"], body["is_mine"], body["review"]) == ("Friend", False, "Good")
    assert body["trail"] == {"id": trail.id, "name": "Map Trail"}
    assert body["rating"] is not None  # Theirs, though I haven't ranked enough
    assert body["moving_time"] == 1200
    assert body["start_date"].startswith("2026-05-01")
    assert body["line"][0] == [5.0, 5.0, 0.0]
    assert body["line"][-1] == [5.0, 5.01, pytest.approx(1106, abs=2)]


def test_the_way_there_and_back_is_left_out(client, session, friend, trail):
    viewpoint = (5.0007, 5.005)  # A side trip of 78 m
    shop = (5.01, 5.007)
    walk = [*ON_TRAIL[:6], viewpoint, *ON_TRAIL[5:8], shop, *ON_TRAIL[7:]]
    hike = review(session, friend, trail, [HOME, (5.01, 4.99), *walk, HOME])
    line = open_hike(client, hike).json()["line"]
    places = [(lon, lat) for lon, lat, _ in line]
    assert viewpoint in places
    assert max(lon for lon, _ in places) < 5.001 and min(places)[1] >= 5.0
    # The shop is skipped without counting as hiked: 1106 m, and the side trip twice
    assert line[-1][2] == pytest.approx(1106 + 2 * 78, abs=5)


def test_gaps_in_a_recording_are_kept_out(client, session, friend, trail):
    points = [*ON_TRAIL[:4], *ON_TRAIL[7:]]
    hike = review(session, friend, trail, points, track_breaks=[4])
    line = open_hike(client, hike).json()["line"]
    assert line[-1][2] == pytest.approx(6 * 110.6, abs=2)
    assert any(a[2] == b[2] and a[1] != b[1] for a, b in zip(line, line[1:]))


def test_a_public_hike_is_for_everyone(client, session, me, trail):
    hike = review(session, add_person(session, "Other"), trail, distance=1106)
    assert reviews(client, trail) == {}
    assert reviews(client, trail, "global") == {"Other": str(hike.id)}
    body = open_hike(client, hike).json()
    assert (body["is_private"], body["distance"]) == (False, 1106)
    assert body["line"]


def test_strava_hikes_show_only_the_review(client, session, me, trail):
    other = add_person(session, "Other")
    hike = review(session, other, trail, source="strava", distance=9, moving_time=9)
    body = open_hike(client, hike).json()
    assert body["review"] == "Good" and body["line"] == []
    assert [body[d] for d in ("start_date", "distance", "moving_time")] == [None] * 3


def test_reviews_say_whether_their_hike_has_a_map(client, session, me, friend, trail):
    """Friends-only hikes too, but not Strava's or those logged by hand."""
    review(session, friend, trail)
    review(session, add_person(session, "Public"), trail)
    review(session, add_person(session, "Hand"), trail, points=None, source="manual")
    review(session, add_person(session, "Strava"), trail, source="strava")
    review(session, me, trail, source="strava")  # My own, which I may see
    found = client.get(f"{API}/ranking/route/{trail.id}").json()["reviews"]
    maps = {r["user"]: r["has_map"] for r in found["friends"] + found["global"]}
    expected = {"Friend": True, "Public": True, "Me": True}
    assert maps == {**expected, "Hand": False, "Strava": False}


@pytest.mark.parametrize(
    "points",
    [[], [HOME, (5.02, 4.99)]],
    ids=["an empty line", "a line nowhere near the trail"],
)
def test_no_map_icon_when_there_is_nothing_to_draw(client, session, me, trail, points):
    other = add_person(session, "Other")
    hike = review(session, other, trail, points=None, source="manual")
    hike.source = "gpx"
    hike.raw_polyline = from_shape(LineString(points), 4326)
    session.commit()
    found = client.get(f"{API}/ranking/route/{trail.id}").json()["reviews"]["global"]
    assert [(r["activity_id"], r["has_map"]) for r in found] == [(str(hike.id), False)]
    assert open_hike(client, hike).json()["line"] == []


@pytest.mark.parametrize("why", ["private", "hidden", "unranked"])
def test_hikes_that_cannot_be_opened(client, session, me, trail, why):
    other = add_person(session, "Other", is_private=why == "private")
    hike = review(session, other, trail)
    if why == "unranked":
        session.delete(session.get(UserRouteRating, (other.id, trail.id)))
    if why == "hidden":
        hike.is_ignored = True
    session.commit()
    assert open_hike(client, hike).status_code == 404
    assert reviews(client, trail, "global") == {}


def test_my_own_hikes(client, session, me, trail):
    strava = review(session, me, trail, source="strava")
    assert open_hike(client, strava).json()["line"]
    session.delete(session.get(UserRouteRating, (me.id, trail.id)))
    by_hand = add_hike(session, me.id, trail.id, moving_time=600)
    session.commit()
    body = open_hike(client, by_hand).json()
    assert (body["is_mine"], body["is_ranked"], body["line"]) == (True, False, [])
    assert body["moving_time"] == 600


def test_several_trails_on_one_hike(client, session, friend, trail):
    """The other trails have no track of their own, but the first one's recording."""
    other = CanonicalRoute(
        name="Next Trail", geometry=from_shape(LineString([(5.0, 5.01), (5.0, 5.02)]))
    )
    session.add(other)
    session.flush()
    points = [(5.0, 5.0 + i / 1000) for i in range(21)]
    first = review(session, friend, trail, points)
    part = review(
        session, friend, other, None, source="manual", part_of_id=first.id, distance=9
    )
    assert reviews(client, other) == {"Friend": str(part.id)}
    assert open_hike(client, part).json()["line"][0][1] == pytest.approx(5.01, abs=1e-3)
    # The Strava rule goes by the recording
    first.source = "strava"
    session.commit()
    assert open_hike(client, part).json()["line"] == []


def test_latest_recorded_hike_is_shown(client, session, friend, trail):
    old = review(session, friend, trail)
    add_hike(session, friend.id, trail.id, start_date=datetime(2026, 6, 1))
    assert reviews(client, trail) == {"Friend": str(old.id)}  # The newer has no track
    assert client.get(f"{API}/activities/{uuid.uuid4()}").status_code == 404


def test_a_long_hike_away_from_its_trail(client, session, me, friend):
    """Comparing every point of one with every point of the other took 7 seconds."""
    winding = [(5 + math.sin(i / 300) / 100, 5 + i / 10_000) for i in range(3000)]
    trail = CanonicalRoute(name="Long", geometry=from_shape(LineString(winding)))
    session.add(trail)
    session.flush()
    beside = [(lon + 0.004, lat) for lon, lat in winding]  # 440 m east of it
    hike = review(session, friend, trail, points=beside)
    session.exec(text("SET LOCAL statement_timeout = '2s'"))

    assert reviews(client, trail) == {"Friend": str(hike.id)}


@pytest.mark.parametrize(
    "started, day",
    [
        (datetime(2026, 5, 1, 14, 37, 9), "2026-05-01"),
        (datetime(2026, 5, 1, 23, 50), "2026-05-01"),
    ],
)
def test_others_are_told_the_day_of_a_hike_not_the_time(
    client, session, friend, trail, started, day
):
    hike = review(session, friend, trail, start_date=started)
    told = f"{day}T00:00:00"
    assert open_hike(client, hike).json()["start_date"] == told
    for path in ("strava/feed", f"strava/activities?user_id={friend.id}"):
        found = client.get(f"{API}/{path}").json()
        found = found["activities"] if isinstance(found, dict) else found
        assert [a["start_date"] for a in found] == [told]


def test_the_time_of_my_own_hike_stays(client, session, me, trail):
    hike = review(session, me, trail, start_date=datetime(2026, 5, 1, 14, 37, 9))
    assert (
        open_hike(client, hike).json()["start_date"].startswith("2026-05-01T14:37:09")
    )


def test_the_day_is_the_one_where_the_trail_is():
    west = CanonicalRoute(
        name="West", geometry=from_shape(LineString([(-122, 37), (-122, 37.01)]))
    )
    # 6:30 in the evening there, and already the next day in UTC
    hike = Activity(source="gpx", start_date=datetime(2026, 5, 2, 1, 30))
    hike.canonical_route = west
    assert day_of(hike).isoformat() == "2026-05-01T00:00:00"
    # A recording can start at midnight UTC on the dot
    hike.start_date = datetime(2026, 5, 2)
    assert day_of(hike).isoformat() == "2026-05-01T00:00:00"
    hike.source = "manual"
    assert day_of(hike).isoformat() == "2026-05-02T00:00:00"


def test_the_feed_says_when_a_review_was_posted(client, session, friend, trail):
    review(session, friend, trail)
    found = client.get(f"{API}/strava/feed").json()["activities"]
    assert [a["reviewed_at"] for a in found] == ["2026-05-02T00:00:00+00:00"]
