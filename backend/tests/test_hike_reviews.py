import uuid
from datetime import datetime, timedelta

import pytest
from sqlmodel import Session, select

from app.models.models import (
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
