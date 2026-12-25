"""Rankings for everyone or only for friends, and deleting them."""

from datetime import datetime

import pytest
from geoalchemy2.shape import from_shape
from shapely.geometry import LineString
from sqlmodel import select

from app.models.models import Activity, Comparison, Follow, UserRouteRating
from tests.conftest import add_hike
from tests.test_flow_fixes import API, as_user, calibrate, person, rate, trail


def rank(client, route, bucket=3, update=False, **review):
    params = {"route_id": route.id, "bucket": bucket, "update": update}
    url = f"{API}/ranking/initialize-with-bucket"
    res = client.post(url, params=params, json=review or None)
    assert res.status_code == 200, res.text


def follow(session, follower, followed, status="accepted"):
    session.add(Follow(follower_id=follower.id, followed_id=followed.id, status=status))
    session.flush()


def where_it_shows(client, viewer, hiker, route):
    """Everywhere someone else's ranking can show up."""
    as_user(viewer)
    hike = hike_on(hiker, route)
    page = client.get(f"{API}/ranking/route/{route.id}").json()
    feed = client.get(f"{API}/strava/feed").json()["activities"]
    circle = client.get(f"{API}/ranking/friends-leaderboard").json()
    theirs = client.get(f"{API}/strava/activities", params={"user_id": str(hiker.id)})
    return {
        "circle review": bool(page["reviews"]["friends"]),
        "circle score": page["circle_avg"] is not None,
        "feed": any(a["id"] == hike for a in feed),
        "circle board": any(r["id"] == route.id for r in circle),
        "their hikes": theirs.status_code == 200 and bool(theirs.json()),
        "hike page": client.get(f"{API}/activities/{hike}").status_code == 200,
    }


def global_reviews(client, viewer, route):
    as_user(viewer)
    page = client.get(f"{API}/ranking/route/{route.id}").json()
    return [r["text"] for r in page["reviews"]["global"]]


def hike_on(hiker, route):
    return next(str(a.id) for a in hiker.activities if a.canonical_route_id == route.id)


@pytest.fixture
def ranked(client, session):
    """A calibrated viewer, and a hiker with a public account who ranked a trail."""
    viewer, hiker = person(session, "viewer"), person(session, "hiker")
    calibrate(session, viewer)
    route = trail(session)
    add_hike(session, hiker.id, route.id)
    as_user(hiker)
    rank(client, route, public_comment="Quiet spot", is_private=True)
    session.refresh(hiker)
    return viewer, hiker, route


def test_friends_only_stays_among_friends(client, session, ranked):
    viewer, hiker, route = ranked
    assert not any(where_it_shows(client, viewer, hiker, route).values())
    # Anyone can follow a public account, so that alone doesn't make a friend
    follow(session, viewer, hiker)
    assert not any(where_it_shows(client, viewer, hiker, route).values())
    follow(session, hiker, viewer, "pending")
    assert not any(where_it_shows(client, viewer, hiker, route).values())
    session.get(Follow, (hiker.id, viewer.id)).status = "accepted"
    session.flush()
    assert all(where_it_shows(client, viewer, hiker, route).values())
    # Friends and the hiker don't find it among everyone's reviews either
    assert global_reviews(client, viewer, route) == []
    assert global_reviews(client, hiker, route) == []


def test_followers_a_private_account_approved_are_friends(client, session, ranked):
    viewer, hiker, route = ranked
    hiker.is_private = True
    follow(session, viewer, hiker, "pending")
    assert not any(where_it_shows(client, viewer, hiker, route).values())
    session.get(Follow, (viewer.id, hiker.id)).status = "accepted"
    session.flush()
    assert all(where_it_shows(client, viewer, hiker, route).values())


def test_changing_who_sees_a_ranking(client, session, ranked):
    viewer, hiker, route = ranked
    rating = session.get(UserRouteRating, (hiker.id, route.id))
    ranked_at = rating.last_ranked_at
    url = f"{API}/ranking/comment/{route.id}"
    client.put(url, json={"public_comment": "Quiet spot", "is_private": False})
    assert (rating.is_private, rating.last_ranked_at) == (False, ranked_at)
    shown = where_it_shows(client, viewer, hiker, route)
    assert shown["hike page"] and not shown["feed"]
    assert global_reviews(client, viewer, route) == ["Quiet spot"]

    # Ranked again without saying, it stays as it was
    as_user(hiker)
    hiker.is_private = True
    rank(client, route, update=True, public_comment="Quiet spot")
    assert rating.is_private is False
    mine = client.get(f"{API}/ranking/personal-leaderboard").json()["routes"]
    assert [r["is_private"] for r in mine] == [False]


@pytest.mark.parametrize("private", [True, False])
def test_older_apps_that_do_not_ask(client, session, private):
    hiker = person(session, "hiker", private=private)
    route = trail(session)
    add_hike(session, hiker.id, route.id)
    as_user(hiker)
    rank(client, route)
    rating = session.get(UserRouteRating, (hiker.id, route.id))
    assert rating.is_private is private


def test_private_rankings_still_count(client, session, ranked):
    viewer, _, route = ranked
    as_user(viewer)
    url = f"{API}/ranking/route/{route.id}"
    # Alone, the average would be the private score itself
    assert client.get(url).json()["global_rating"] is None
    for name, score in (("second", 4.0), ("third", 4.0)):
        rate(session, person(session, name), route, score)
    assert client.get(url).json()["global_rating"] == 5.5  # 8.5, 4 and 4


def test_deleting_a_ranking(client, session):
    me = person(session, "me")
    routes = [trail(session, f"Trail {i}") for i in range(3)]
    as_user(me)
    for route in routes:
        add_hike(session, me.id, route.id)
        rank(client, route, public_comment="Nice")
    one, two, three = routes
    for winner, loser in ((one, two), (two, three)):
        params = {"winner_id": winner.id, "loser_id": loser.id}
        assert client.post(f"{API}/ranking/vote", params=params).status_code == 200
    kept = session.get(UserRouteRating, (me.id, three.id)).rating_score

    for _ in range(2):  # A double tap
        assert client.delete(f"{API}/ranking/route/{one.id}").status_code == 200
    left = session.exec(select(Comparison)).all()
    assert [(c.winner_route_id, c.loser_route_id) for c in left] == [(two.id, three.id)]
    assert session.get(UserRouteRating, (me.id, three.id)).rating_score == kept
    page = client.get(f"{API}/ranking/route/{one.id}").json()
    assert not page["is_ranked"] and page["reviews"] == {"friends": [], "global": []}
    # The hike itself stays, ready to be ranked again
    assert page["times_hiked"] == 1 and len(session.exec(select(Activity)).all()) == 3
    board = client.get(f"{API}/ranking/personal-leaderboard").json()["routes"]
    assert {r["name"]: r["is_ranked"] for r in board}["Trail 0"] is False


def test_deleting_leaves_other_peoples_rankings(client, session, ranked):
    viewer, hiker, route = ranked
    as_user(viewer)
    client.delete(f"{API}/ranking/route/{route.id}")
    assert session.get(UserRouteRating, (hiker.id, route.id))


def go(client, person, is_private):
    as_user(person)
    res = client.patch(f"{API}/users/me", json={"is_private": is_private})
    assert res.status_code == 200


def test_going_private_makes_unapproved_followers_ask_again(client, session, ranked):
    viewer, hiker, route = ranked
    friend = person(session, "friend")
    for one, other in ((viewer, hiker), (friend, hiker), (hiker, friend)):
        follow(session, one, other)
    go(client, hiker, True)
    assert not any(where_it_shows(client, viewer, hiker, route).values())
    assert where_it_shows(client, friend, hiker, route)["hike page"]

    as_user(hiker)
    asked = client.get(f"{API}/users/requests").json()
    assert [r["follower_id"] for r in asked] == [str(viewer.id)]
    client.post(f"{API}/users/requests/{viewer.id}/approve")
    assert all(where_it_shows(client, viewer, hiker, route).values())
    go(client, hiker, True)  # Already private: the approval stays
    assert all(where_it_shows(client, viewer, hiker, route).values())


def test_going_public_and_private_again_approves_nobody(client, session, ranked):
    viewer, hiker, route = ranked
    go(client, hiker, True)
    as_user(viewer)
    follow_url = f"{API}/users/follow/{hiker.id}"
    assert client.post(follow_url).json()["status"] == "pending"
    go(client, hiker, False)
    go(client, hiker, True)
    assert not any(where_it_shows(client, viewer, hiker, route).values())


@pytest.mark.parametrize("source", ["gpx", "strava", "part of strava"])
def test_lists_say_no_more_than_the_hikes_page(client, session, ranked, source):
    viewer, hiker, route = ranked
    follow(session, viewer, hiker)
    follow(session, hiker, viewer)
    hike = hiker.activities[0]
    hike.name, hike.notes = "From my house on Elm St", "Key under the mat"
    hike.start_date = datetime(2026, 5, 1, 7, 12)
    hike.distance, hike.moving_time = 6600, 7000
    hike.on_trail_m, hike.on_trail_s = 1100, 900
    line = from_shape(LineString([(5.0, 5.0), (5.0, 5.01)]), 4326)
    if source == "part of strava":
        whole = Activity(user_id=hiker.id, source="strava", raw_polyline=line)
        session.add(whole)
        session.flush()
        hike.source, hike.part_of_id = "manual", whole.id
    else:
        hike.source, hike.raw_polyline, hike.strava_activity_id = source, line, 987654
    session.commit()

    as_user(viewer)
    page = client.get(f"{API}/activities/{hike.id}").json()
    feed = client.get(f"{API}/strava/feed").json()["activities"]
    url = f"{API}/strava/activities"
    theirs = client.get(url, params={"user_id": str(hiker.id)}).json()
    for item in (next(a for a in feed if a["id"] == str(hike.id)), theirs[0]):
        assert not {"name", "notes", "strava_activity_id"} & item.keys()
        for field in ("start_date", "distance", "moving_time"):
            assert item[field] == page[field], field
        assert (item["distance"] is None) == ("strava" in source)
    as_user(hiker)
    assert client.get(url).json()[0]["name"] == "From my house on Elm St"
