import uuid
from datetime import datetime, timedelta

import pytest
from sqlmodel import Session, select

from app.models.models import (
    Activity,
    CanonicalRoute,
    HikeReview,
    User,
    UserRouteRating,
)
from tests.conftest import add_hike

API = "/api/v1"


@pytest.fixture(name="trail")
def trail_fixture(client, session: Session):
    user = User(username=f"reviewer_{uuid.uuid4().hex[:8]}", display_name="A")
    session.add(user)
    trail = CanonicalRoute(
        name="Review Ridge", geometry="SRID=4326;LINESTRING(0 0,0.01 0.01)"
    )
    session.add(trail)
    session.flush()
    hikes = [
        add_hike(
            session,
            user.id,
            trail.id,
            start_date=datetime(2026, 5, 1) + timedelta(days=day),
        )
        for day in range(3)
    ]
    return user, trail, hikes


def review(client, trail, hike, bucket, text=None, **query):
    response = client.post(
        f"{API}/ranking/initialize-with-bucket",
        params={"route_id": trail.id, "bucket": bucket, "activity_id": hike.id} | query,
        json={"public_comment": text},
    )
    assert response.status_code == 200, response.text
    return response.json()["status"]


def score(session, user, trail):
    rating = session.get(UserRouteRating, (user.id, trail.id))
    return rating and rating.rating_score


def texts(session):
    return {r.activity_id: r.public_comment for r in session.exec(select(HikeReview))}


def test_score_is_the_average_of_each_hikes_review(client, session, trail):
    user, route, (first, second, third) = trail
    review(client, route, first, 3, "Clear")
    assert score(session, user, route) == 8.5
    review(client, route, second, 1, "Fog")
    assert score(session, user, route) == 5.25
    review(client, route, third, 2, "Windy")
    assert score(session, user, route) == pytest.approx(16 / 3)

    page = client.get(f"{API}/ranking/route/{route.id}").json()
    assert [r["text"] for r in page["my_reviews"]] == ["Windy", "Fog", "Clear"]
    assert [r["activity_id"] for r in page["reviews"]["global"]] == [
        str(third.id),
        str(second.id),
        str(first.id),
    ]


def test_changing_one_review_leaves_the_others(client, session, trail):
    user, route, (first, second, third) = trail
    for hike, bucket, text in ((first, 3, "Clear"), (second, 1, "Fog")):
        review(client, route, hike, bucket, text)
    review(client, route, third, 2, "Windy")

    assert review(client, route, first, 1, "Changed", update=True) == "success"
    assert score(session, user, route) == pytest.approx(9.5 / 3)
    response = client.put(
        f"{API}/ranking/comment/{route.id}",
        params={"activity_id": second.id},
        json={"public_comment": "Thick fog"},
    )
    assert response.status_code == 200
    assert score(session, user, route) == pytest.approx(9.5 / 3)
    assert texts(session) == {
        first.id: "Changed",
        second.id: "Thick fog",
        third.id: "Windy",
    }


def test_deleting_reviews_one_by_one(client, session, trail):
    user, route, (first, second, _) = trail
    review(client, route, first, 3, "Clear")
    review(client, route, second, 1, "Fog")

    assert client.delete(f"{API}/ranking/review/{second.id}").status_code == 200
    assert score(session, user, route) == 8.5
    assert texts(session) == {first.id: "Clear"}
    assert session.get(UserRouteRating, (user.id, route.id)).public_comment == "Clear"
    # Twice is fine, and the last one takes the ranking with it
    assert client.delete(f"{API}/ranking/review/{second.id}").status_code == 200
    client.delete(f"{API}/ranking/review/{first.id}")
    assert score(session, user, route) is None


def test_hidden_hikes_review_stops_counting(client, session, trail):
    user, route, (first, second, _) = trail
    review(client, route, first, 3)
    review(client, route, second, 1)
    assert (
        client.post(
            f"{API}/strava/ignore", params={"activity_id": second.id}
        ).status_code
        == 200
    )
    assert score(session, user, route) == 8.5
    assert (
        client.post(
            f"{API}/strava/restore", params={"activity_id": second.id}
        ).status_code
        == 200
    )
    assert score(session, user, route) == 5.25


def test_a_repeated_request_adds_nothing(client, session, trail):
    user, route, (first, *_) = trail
    review(client, route, first, 3, "Clear")
    assert review(client, route, first, 3, "Clear") == "already_ranked"
    assert texts(session) == {first.id: "Clear"}
    assert score(session, user, route) == 8.5


def test_deleting_the_ranking_deletes_every_review(client, session, trail):
    user, route, (first, second, _) = trail
    review(client, route, first, 3)
    review(client, route, second, 1)
    assert client.delete(f"{API}/ranking/route/{route.id}").status_code == 200
    assert texts(session) == {}


def test_deleting_the_only_reviewed_hike_unranks_the_trail(client, session, trail):
    user, route, (first, *_) = trail
    review(client, route, first, 3, "Clear")

    def shown():
        page = client.get(f"{API}/ranking/route/{route.id}").json()
        rows = client.get(f"{API}/ranking/personal-leaderboard").json()["routes"]
        ranked = [r for r in rows if r["is_ranked"]]
        feed = client.get(f"{API}/strava/feed").json()["activities"]
        return page["is_ranked"], len(ranked), len(feed)

    assert shown() == (True, 1, 1)
    client.post(f"{API}/strava/ignore", params={"activity_id": first.id})
    # Two other hikes of the trail are still there
    assert shown() == (False, 0, 0)
    client.post(f"{API}/strava/restore", params={"activity_id": first.id})
    assert shown() == (True, 1, 1)
    assert score(session, user, route) == 8.5


def test_reviewing_again_after_deleting_the_reviewed_hike(client, session, trail):
    user, route, (first, second, _) = trail
    review(client, route, first, 3, "Clear")
    rating = session.get(UserRouteRating, (user.id, route.id))
    rating.rating_score = rating.rating_mu = 9.4  # As choices would leave it
    client.post(f"{API}/strava/ignore", params={"activity_id": first.id})

    assert review(client, route, second, 3, "Again") == "success"
    session.refresh(rating)
    assert rating.rating_score == 8.5


def placed(session, hike):
    return session.get(HikeReview, hike.id).placed_score


def rank_above(client, session, user, other, trail, winner, loser):
    response = client.post(
        f"{API}/ranking/vote",
        params={"winner_id": winner.id, "loser_id": loser.id, "pinned_id": trail.id},
    )
    assert response.status_code == 200, response.text
    session.expire_all()
    return score(session, user, trail), score(session, user, other)


@pytest.fixture(name="other")
def other_fixture(client, session, trail):
    """A second trail, ranked Peak, to choose against."""
    user, *_ = trail
    other = CanonicalRoute(
        name="Other Peak", geometry="SRID=4326;LINESTRING(1 1,1.01 1.01)"
    )
    session.add(other)
    session.flush()
    hike = add_hike(session, user.id, other.id, start_date=datetime(2026, 4, 1))
    review(client, other, hike, 3)
    return other


def test_each_review_keeps_where_its_choices_put_it(client, session, trail, other):
    user, route, (first, second, _) = trail
    review(client, route, first, 3, "Clear")
    alone, _ = rank_above(client, session, user, other, route, route, other)
    assert alone > 8.5
    assert placed(session, first) == alone

    # A second Peak starts where the first one is, so the trail doesn't drop
    review(client, route, second, 3, "Hazy")
    assert score(session, user, route) == pytest.approx(alone)

    # The choices asked now move the new review alone, and the trail is the average
    mine, _ = rank_above(client, session, user, other, route, other, route)
    assert placed(session, first) == alone
    assert placed(session, second) < alone
    assert mine == pytest.approx((alone + placed(session, second)) / 2)

    # Without it, the trail is where the first one left it
    client.delete(f"{API}/ranking/review/{second.id}")
    assert score(session, user, route) == pytest.approx(alone)


def test_a_review_said_again_stays_where_it_was(client, session, trail, other):
    user, route, (first, *_) = trail
    review(client, route, first, 3, "Clear")
    mine, _ = rank_above(client, session, user, other, route, route, other)

    review(client, route, first, 3, "Still clear", update=True)
    assert score(session, user, route) == pytest.approx(mine)
    # At another level it starts at that level
    review(client, route, first, 1, "Changed my mind", update=True)
    assert score(session, user, route) == 2.0


def test_the_other_trail_of_a_choice_moves_as_a_whole(client, session, trail, other):
    user, route, (first, *_) = trail
    review(client, route, first, 3, "Clear")
    _, theirs = rank_above(client, session, user, other, route, route, other)
    assert theirs < 8.5
    held = session.exec(
        select(HikeReview)
        .join(Activity, Activity.id == HikeReview.activity_id)
        .where(Activity.canonical_route_id == other.id)
    ).one()
    assert held.placed_score == pytest.approx(theirs)


def test_the_page_shows_the_trails_score_beside_every_review(client, session, trail):
    user, route, (first, second, _) = trail
    review(client, route, first, 3, "Clear")
    review(client, route, second, 1, "Fog")
    page = client.get(f"{API}/ranking/route/{route.id}").json()
    shown = [r["rating"] for r in page["reviews"]["global"]]
    assert set(shown) <= {None, 5.25}
