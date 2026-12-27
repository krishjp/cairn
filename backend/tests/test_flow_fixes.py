"""Problems found by testing the user flows, one test each."""

from datetime import datetime

import pytest
from sqlalchemy import event
from sqlmodel import Session, select

from app.api.deps import get_current_user, get_optional_user
from app.main import app
from app.models.models import (
    Activity,
    CanonicalRoute,
    Comparison,
    Follow,
    User,
    UserRouteRating,
)
from tests.conftest import add_hike

API = "/api/v1"


def person(session: Session, name: str, private=False) -> User:
    user = User(display_name=name, username=f"fix_{name}", is_private=private)
    session.add(user)
    session.flush()
    return user


def trail(session: Session, name: str = "Fix Trail") -> CanonicalRoute:
    route = CanonicalRoute(
        name=name, geometry="LINESTRING(0 0, 0 0.01)", length_m=1100.0
    )
    session.add(route)
    session.flush()
    return route


def rate(session, user, route, score, comment=None) -> Activity:
    session.add(
        UserRouteRating(
            user_id=user.id,
            canonical_route_id=route.id,
            rating_score=score,
            rating_mu=score,
            rating_sigma=1.0,
            is_private=user.is_private,
            public_comment=comment,
            last_ranked_at=datetime(2026, 1, 2, 3, 0),
        )
    )
    return add_hike(
        session, user.id, route.id, start_date=datetime(2026, 1, 1), name=route.name
    )


def calibrate(session, user):
    for i in range(5):
        rate(session, user, trail(session, f"{user.display_name} warm-up {i}"), 1.0)


def as_user(user: User):
    app.dependency_overrides[get_current_user] = lambda: user


def public_score(client, route):
    """The global score on every surface that shows one, which must agree."""
    detail = client.get(f"{API}/ranking/route/{route.id}").json()
    search = client.get(f"{API}/routes/search", params={"q": route.name}).json()
    board = client.get(f"{API}/ranking/leaderboard", params={"limit": 100}).json()
    trending = client.get(f"{API}/ranking/trending", params={"limit": 100}).json()
    listed = [
        {r["id"]: r["global_rating"] for r in rows}.get(route.id)
        for rows in (board, trending)
    ]
    scores = {detail["global_rating"], search[0]["rating"], *listed}
    assert len(scores) == 1, scores
    return scores.pop()


def test_private_scores_need_three_ratings(client, session):
    viewer = person(session, "viewer")
    calibrate(session, viewer)
    route = trail(session)
    as_user(viewer)

    private = person(session, "private", private=True)
    rate(session, private, route, 9.0)
    assert public_score(client, route) is None

    rate(session, person(session, "public"), route, 3.0)
    assert public_score(client, route) == 3.0  # Not the average, which gives 9 away

    rate(session, person(session, "third"), route, 6.0)
    assert public_score(client, route) == 6.0


def test_turning_private_leaves_what_was_shared(client, session):
    """Who sees a ranking is chosen with it, not by the account."""
    viewer = person(session, "viewer")
    calibrate(session, viewer)
    route = trail(session)
    hiker = person(session, "hiker")
    rate(session, hiker, route, 9.0)
    as_user(viewer)
    assert public_score(client, route) == 9.0

    as_user(hiker)
    client.patch(f"{API}/users/me", json={"is_private": True})
    as_user(viewer)
    assert public_score(client, route) == 9.0


def test_only_their_own_scores_are_hidden_before_calibration(client, session):
    viewer = person(session, "viewer")
    friend = person(session, "friend")
    session.add(Follow(follower_id=viewer.id, followed_id=friend.id))
    route = trail(session)
    rate(session, friend, route, 9.0)
    rate(session, viewer, route, 4.0)
    as_user(viewer)
    client.post(f"{API}/routes/bookmark/{route.id}")

    mine = client.get(f"{API}/ranking/personal-leaderboard").json()
    assert mine["hikes_until_scores"] == 4
    assert [(r["personal_score"], r["bucket"]) for r in mine["routes"]] == [
        (None, None)
    ]
    friends = client.get(f"{API}/ranking/friends-leaderboard").json()
    assert friends[0]["friends_avg_score"] == 9.0  # The friend's, so it shows
    search = client.get(f"{API}/routes/search", params={"q": route.name}).json()
    bookmarks = client.get(f"{API}/routes/bookmarks").json()
    assert search[0]["rating"] == 6.5 and bookmarks[0]["rating"] == 6.5  # 9 and 4
    detail = client.get(f"{API}/ranking/route/{route.id}").json()
    assert (detail["circle_avg"], detail["global_rating"]) == (9.0, 6.5)
    assert detail["personal_rating"] is None
    assert [r["rating"] for r in detail["my_reviews"]] in ([], [None])
    pair = client.get(f"{API}/ranking/next-pair", params={"fixed_route_id": route.id})
    for body in (mine["routes"][0], friends[0], detail, pair.json()["route_a"]):
        assert not {"rating_score", "rating_mu"} & set(body)


def test_search_signed_out_has_no_scores(client, session):
    route = trail(session, "Signed Out Trail")
    rate(session, person(session, "hiker"), route, 9.0)
    app.dependency_overrides[get_optional_user] = lambda: None

    res = client.get(f"{API}/routes/search", params={"q": route.name})

    assert res.json()[0]["rating"] is None


def test_unrated_trail_has_no_score(client, session):
    viewer = person(session, "viewer")
    calibrate(session, viewer)
    route = trail(session, "Nobody Rated This")
    as_user(viewer)
    assert public_score(client, route) is None


def test_hidden_hike_hides_its_rating_until_restored(client, session):
    viewer = person(session, "viewer")
    calibrate(session, viewer)
    hiker = person(session, "hiker")
    session.add(Follow(follower_id=viewer.id, followed_id=hiker.id))
    route = trail(session)
    activity = rate(session, hiker, route, 9.0, comment="Secret spot")

    def seen():
        as_user(viewer)
        detail = client.get(f"{API}/ranking/route/{route.id}").json()
        return (
            public_score(client, route),
            detail["circle_avg"],
            len(detail["reviews"]["global"]),
        )

    def act(path):
        as_user(hiker)
        client.post(f"{API}/strava/{path}", params={"activity_id": str(activity.id)})

    assert seen() == (9.0, 9.0, 1)
    act("ignore")
    assert seen() == (None, None, 0)
    as_user(hiker)
    assert client.get(f"{API}/ranking/personal-leaderboard").json()["routes"] == []
    act("restore")
    assert seen() == (9.0, 9.0, 1)


def test_moving_a_hike_leaves_no_rating_behind(client, session):
    hiker = person(session, "hiker")
    old, new = trail(session, "Old One"), trail(session, "New One")
    activity = rate(session, hiker, old, 9.0, comment="Great")
    calibrate(session, hiker)
    as_user(hiker)

    client.post(
        f"{API}/strava/promote",
        params={"activity_id": str(activity.id), "route_id": new.id},
    )

    detail = client.get(f"{API}/ranking/route/{old.id}").json()
    assert detail["global_rating"] is None and detail["personal_rating"] is None
    assert detail["reviews"]["global"] == []


def test_cannot_rank_a_hike_never_logged(client, session):
    hiker = person(session, "hiker")
    route = trail(session)
    as_user(hiker)

    res = client.post(
        f"{API}/ranking/initialize-with-bucket",
        params={"route_id": route.id, "bucket": 3},
    )

    assert res.status_code == 400 and "Log this hike" in res.json()["detail"]
    assert session.exec(select(UserRouteRating)).all() == []


def test_logging_again_updates_comment_and_bucket(client, session):
    hiker = person(session, "hiker")
    route = trail(session)
    rate(session, hiker, route, 7.4, comment="First visit")
    as_user(hiker)

    def update(bucket, comment):
        client.post(
            f"{API}/ranking/initialize-with-bucket",
            params={
                "route_id": route.id,
                "bucket": bucket,
                "public_comment": comment,
                "update": True,
            },
        )
        rating = session.get(UserRouteRating, (hiker.id, route.id))
        return rating.rating_score, rating.public_comment

    assert update(3, "Still great") == (7.4, "Still great")  # Same bucket, same score
    assert update(1, "Crowded") == (2.0, "Crowded")


def test_feed_shows_a_trail_once_and_votes_do_not_reorder_it(client, session):
    hiker = person(session, "hiker")
    first, second = trail(session, "Older"), trail(session, "Newer")
    rate(session, hiker, first, 5.0)
    rate(session, hiker, second, 6.0)
    session.get(UserRouteRating, (hiker.id, second.id)).last_ranked_at = datetime(
        2026, 2, 1
    )
    latest = add_hike(
        session, hiker.id, first.id, start_date=datetime(2026, 3, 1), name="Again"
    )
    as_user(hiker)

    def feed():
        return client.get(f"{API}/strava/feed").json()["activities"]

    assert [a["trail_name"] for a in feed()] == ["Newer", "Older"]
    assert feed()[1]["id"] == str(latest.id)

    params = {"winner_id": first.id, "loser_id": second.id}
    client.post(f"{API}/ranking/vote", params=params)
    assert [a["trail_name"] for a in feed()] == ["Newer", "Older"]

    # The same vote sent twice counts once
    score = session.get(UserRouteRating, (hiker.id, first.id)).rating_score
    client.post(f"{API}/ranking/vote", params=params)
    assert session.get(UserRouteRating, (hiker.id, first.id)).rating_score == score
    assert len(session.exec(select(Comparison)).all()) == 1


def test_times_carry_a_zone_but_logged_days_do_not(client, session):
    hiker = person(session, "hiker")
    route = trail(session)
    rate(session, hiker, route, 5.0, comment="Evening")
    add_hike(session, hiker.id, trail(session, "x").id, start_date=datetime(2026, 1, 1))
    as_user(hiker)

    detail = client.get(f"{API}/ranking/route/{route.id}").json()
    assert detail["reviews"]["global"][0]["date"] == "2026-01-02T03:00:00+00:00"
    feed = client.get(f"{API}/strava/feed").json()["activities"]
    assert feed[0]["start_date"] == "2026-01-01T00:00:00"


@pytest.mark.parametrize("method", ["public", "follow_again"])
def test_pending_request_is_accepted_once_public(client, session, method):
    fan, star = person(session, "fan"), person(session, "star", private=True)
    as_user(fan)
    client.post(f"{API}/users/follow/{star.id}")
    if method == "public":
        as_user(star)
        client.patch(f"{API}/users/me", json={"is_private": False})
    else:
        star.is_private = False
        session.add(star)
        session.flush()
        client.post(f"{API}/users/follow/{star.id}")

    assert session.get(Follow, (fan.id, star.id)).status == "accepted"


def test_cancelling_a_request_keeps_an_approved_follow(client, session):
    fan, star = person(session, "fan"), person(session, "star", private=True)
    session.add(Follow(follower_id=fan.id, followed_id=star.id, status="accepted"))
    session.flush()
    as_user(fan)

    res = client.post(f"{API}/users/unfollow/{star.id}", params={"pending_only": True})

    assert res.json()["status"] == "accepted"
    assert session.get(Follow, (fan.id, star.id))


def test_logging_a_hidden_hike_again_brings_it_back(client, session):
    hiker = person(session, "hiker")
    route = trail(session)
    as_user(hiker)
    body = {"route_id": route.id, "hiked_on": "2026-05-01"}
    first = client.post(f"{API}/activities/manual", json=body).json()["activity"]
    client.post(f"{API}/strava/ignore", params={"activity_id": first["id"]})

    again = client.post(f"{API}/activities/manual", json=body).json()

    assert again["already_logged"] and again["activity"]["is_ignored"] is False


def test_bookmarking_a_missing_trail_is_404(client, session):
    as_user(person(session, "hiker"))
    assert client.post(f"{API}/routes/bookmark/999999").status_code == 404


def test_hiding_one_trail_of_a_recording_hides_it_all(client, session):
    """Hidden alone, a part was in no list, so it could never be brought back."""
    hiker = person(session, "hiker")
    first, second = trail(session, "First"), trail(session, "Second")
    recording = add_hike(session, hiker.id, first.id)
    part = add_hike(session, hiker.id, second.id, part_of_id=recording.id)
    as_user(hiker)

    client.post(f"{API}/strava/ignore", params={"activity_id": part.id})
    hidden = client.get(f"{API}/strava/ignored").json()
    assert [h["id"] for h in hidden] == [str(recording.id)]
    session.expire_all()
    assert recording.is_ignored and part.is_ignored

    client.post(f"{API}/strava/restore", params={"activity_id": part.id})
    session.expire_all()
    assert not recording.is_ignored and not part.is_ignored


def test_a_hike_without_a_date_is_not_the_latest(client, session):
    """A GPX file without times has no date, which the database sorts first."""
    hiker = person(session, "hiker")
    route = trail(session)
    add_hike(
        session, hiker.id, route.id, notes="Dated", start_date=datetime(2026, 5, 1)
    )
    add_hike(session, hiker.id, route.id, notes="Undated")
    as_user(hiker)

    listed = client.get(f"{API}/ranking/personal-leaderboard").json()["routes"][0]
    assert (listed["notes"], listed["start_date"]) == ("Dated", "2026-05-01T00:00:00")
    pair = client.get(
        f"{API}/ranking/next-pair", params={"fixed_route_id": route.id}
    ).json()
    assert pair["route_a"]["strava_notes"] == "Dated"
    recent = client.get(f"{API}/strava/activities", params={"limit": 1}).json()
    assert [h["notes"] for h in recent] == ["Dated"]


def test_my_rankings_asks_the_database_no_more_for_more_trails(client, session):
    hiker = person(session, "hiker")
    as_user(hiker)
    queries = []

    def count(*_):
        queries.append(1)

    def asked(trails: int) -> int:
        for i in range(trails):
            rate(session, hiker, trail(session, f"Ranked {trails} {i}"), 5.0)
            add_hike(session, hiker.id, trail(session, f"Unranked {trails} {i}").id)
        session.commit()
        queries.clear()
        event.listen(session.connection(), "before_cursor_execute", count)
        body = client.get(f"{API}/ranking/personal-leaderboard").json()
        event.remove(session.connection(), "before_cursor_execute", count)
        assert all(r["start_date"] for r in body["routes"] if r["is_ranked"])
        return len(queries)

    assert asked(2) == asked(8)


def test_a_recording_is_on_each_trail_once(client, session):
    hiker = person(session, "hiker")
    first, second, third = (trail(session, n) for n in ("One", "Two", "Three"))
    line = "LINESTRING(5 5, 5 5.02)"
    recording = add_hike(session, hiker.id, first.id, raw_polyline=line)
    part = add_hike(session, hiker.id, second.id, part_of_id=recording.id)
    as_user(hiker)

    def move(hike, to):
        params = {"activity_id": hike.id, "route_id": to.id}
        return client.post(f"{API}/strava/promote", params=params).status_code

    assert (move(recording, second), move(part, first)) == (409, 409)
    assert (move(recording, first), move(part, third)) == (200, 200)


def test_a_hikers_list_asks_once_for_its_trails(client, session):
    hiker = person(session, "hiker")
    for i in range(6):
        route = CanonicalRoute(name=f"Trail {i}", geometry="LINESTRING(5 5, 5 5.02)")
        session.add(route)
        session.flush()
        add_hike(session, hiker.id, route.id)
    session.commit()
    session.expunge_all()

    def asked(limit):
        queries = []

        def count(*args):
            queries.append(args[2])

        event.listen(session.connection(), "before_cursor_execute", count)
        hikes = client.get(f"{API}/strava/activities", params={"limit": limit}).json()
        event.remove(session.connection(), "before_cursor_execute", count)
        session.expunge_all()
        assert len(hikes) == limit and all(hike["trail_name"] for hike in hikes)
        return len(queries)

    assert asked(1) == asked(6)


def test_a_trail_says_whether_it_is_bookmarked(client, session):
    as_user(person(session, "hiker"))
    route = trail(session)
    page = f"{API}/ranking/route/{route.id}"
    assert client.get(page).json()["is_bookmarked"] is False

    client.post(f"{API}/routes/bookmark/{route.id}")

    assert client.get(page).json()["is_bookmarked"] is True
    assert [t["id"] for t in client.get(f"{API}/routes/bookmarks").json()] == [route.id]


def test_a_bookmark_says_where_and_when(client, session):
    as_user(person(session, "hiker"))
    in_park, in_town = trail(session, "In a park"), trail(session, "In town")
    in_park.area, in_park.town, in_park.region = "Zion National Park", "Hurricane", "Utah"
    in_town.town, in_town.region = "Irvine", "California"
    session.commit()

    client.post(f"{API}/routes/bookmark/{in_park.id}")
    client.post(f"{API}/routes/bookmark/{in_town.id}")

    saved = client.get(f"{API}/routes/bookmarks").json()
    assert [t["location"] for t in saved] == [
        "Irvine, California",
        "Zion National Park, Utah",
    ]
    assert all(t["saved_at"] for t in saved)


def test_the_feed_comes_a_page_at_a_time(client, session):
    hiker = person(session, "hiker")
    for number in range(5):
        rate(session, hiker, trail(session, f"Trail {number}"), 5.0)
    as_user(hiker)

    def page(offset):
        params = {"limit": 2, "offset": offset}
        found = client.get(f"{API}/strava/feed", params=params).json()
        return [a["id"] for a in found["activities"]], found["has_more"]

    pages = [page(0), page(2), page(4)]
    assert [more for _, more in pages] == [True, True, False]
    ids = [id for found, _ in pages for id in found]
    assert len(ids) == len(set(ids)) == 5
