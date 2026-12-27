import uuid

from app.models.models import HikeReview
from tests.test_flow_fixes import API, as_user, person
from tests.test_review_photos import reviewed_hike, upload


def page(client, user):
    return client.get(f"{API}/users/{user.id}/profile").json()


def follow(client, follower, followed):
    as_user(follower)
    client.post(f"{API}/users/follow/{followed.id}")


def test_a_page_has_their_trails_reviews_and_photos(client, session):
    hiker, route, hike = reviewed_hike(client, session)
    upload(client, hike["id"])
    review = session.get(HikeReview, uuid.UUID(hike["id"]))
    review.public_comment = "Good"
    session.add(review)
    session.commit()
    other = person(session, "other")
    as_user(other)

    seen = page(client, hiker)

    assert [t["route_id"] for t in seen["trails"]] == [route.id]
    assert [r["activity_id"] for r in seen["reviews"]] == [hike["id"]]
    assert [p["hike"] for p in seen["photos"]] == [hike["id"]]
    assert (seen["is_me"], seen["can_view"], seen["follow_status"]) == (
        False,
        True,
        None,
    )


def test_a_friends_only_hike_is_not_shown_to_others(client, session):
    hiker, _, hike = reviewed_hike(client, session, private=True)
    upload(client, hike["id"])
    as_user(person(session, "other"))

    seen = page(client, hiker)

    assert (seen["trails"], seen["reviews"], seen["photos"]) == ([], [], [])


def test_a_private_account_shows_only_who_they_are_until_approved(client, session):
    hiker, _, hike = reviewed_hike(client, session)
    upload(client, hike["id"])
    hiker.is_private = True
    session.add(hiker)
    session.commit()
    fan = person(session, "fan")
    follow(client, fan, hiker)

    waiting = page(client, hiker)
    assert (waiting["can_view"], waiting["follow_status"]) == (False, "pending")
    assert (waiting["trails"], waiting["reviews"], waiting["photos"]) == ([], [], [])

    as_user(hiker)
    client.post(f"{API}/users/requests/{fan.id}/approve")
    as_user(fan)

    approved = page(client, hiker)
    assert approved["can_view"] and approved["followers"] == 1
    assert len(approved["trails"]) == len(approved["photos"]) == 1


def test_it_says_who_you_follow_that_follows_them(client, session):
    me, friend, them = (person(session, name) for name in ("me", "friend", "them"))
    follow(client, friend, them)
    follow(client, them, me)
    follow(client, me, friend)

    seen = page(client, them)

    assert seen["followed_by"] == [friend.display_name or friend.username]
    assert seen["follows_me"] is True


def test_your_own_page_and_a_missing_one(client, session):
    me = person(session, "me")
    as_user(me)

    assert page(client, me)["is_me"] is True
    missing = client.get(f"{API}/users/00000000-0000-0000-0000-000000000000/profile")
    assert missing.status_code == 404
