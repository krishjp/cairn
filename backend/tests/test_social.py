import pytest
from tests.conftest import add_hike
from app.models.models import UserRouteRating
from app.models.models import User, Follow, CanonicalRoute
from sqlmodel import Session
from app.services.ranking import record_comparison


def test_follow_user(session: Session):
    u1 = User(display_name="User 1", username="user1")
    u2 = User(display_name="User 2", username="user2")
    session.add(u1)
    session.add(u2)
    session.commit()

    follow = Follow(follower_id=u1.id, followed_id=u2.id)
    session.add(follow)
    session.commit()

    session.refresh(u1)
    assert len(u1.following) == 1
    assert u1.following[0].id == u2.id


@pytest.mark.anyio
async def test_private_follow_approval(session: Session):
    u1 = User(display_name="Requester", username="requester")
    u2 = User(display_name="Private User", username="private", is_private=True)
    session.add(u1)
    session.add(u2)
    session.commit()

    # request follow
    from app.api.v1.endpoints.users import follow_user, approve_request

    res = await follow_user(user_id=u2.id, session=session, current_user=u1)
    assert res["status"] == "pending"

    # verify u1 is NOT yet following u2
    session.refresh(u1)
    assert len(u1.following) == 0

    # approve follow
    await approve_request(follower_id=u1.id, session=session, current_user=u2)

    # verify u1 IS now following u2
    session.refresh(u1)
    assert len(u1.following) == 1
    assert u1.following[0].id == u2.id


def test_friends_leaderboard(session: Session):
    # Setup users and relationships
    me = User(display_name="Me", username="me")
    friend = User(display_name="Friend", username="friend")
    session.add(me)
    session.add(friend)
    session.commit()

    follow = Follow(follower_id=me.id, followed_id=friend.id, status="accepted")
    session.add(follow)

    # Setup routes and friend's ratings
    r1 = CanonicalRoute(name="Trail 1", geometry="LINESTRING(0 0, 1 1)")
    r2 = CanonicalRoute(name="Trail 2", geometry="LINESTRING(2 2, 3 3)")
    session.add(r1)
    session.add(r2)
    session.commit()

    # friend likes r1 more than r2
    record_comparison(session, friend.id, r1.id, r2.id)
    for route in (r1, r2):
        add_hike(session, friend.id, route.id)
    for i in range(5):  # Enough for me to see scores
        mine = CanonicalRoute(name=f"Mine {i}", geometry="LINESTRING(0 0, 1 1)")
        session.add(mine)
        session.flush()
        session.add(UserRouteRating(user_id=me.id, canonical_route_id=mine.id))
        add_hike(session, me.id, mine.id)

    # query friends leaderboard for 'me'
    from app.api.v1.endpoints.ranking import get_friends_leaderboard

    results = get_friends_leaderboard(session=session, current_user=me)

    assert len(results) == 2
    # r1 should be first because friend ranked it higher
    assert results[0]["name"] == "Trail 1"
    assert results[0]["friends_avg_score"] > 5.0
    assert results[1]["friends_avg_score"] < 5.0


def test_search_takes_wildcards_as_written(client, session):
    """A lone % listed everyone."""
    session.add(User(display_name="Me", username="wild_me"))
    session.add(User(display_name="100% Hiker", username="wild_percent"))
    session.add(User(display_name="Plain", username="wildplain"))
    session.flush()

    def found(query):
        res = client.get("/api/v1/users/search", params={"query": query})
        return sorted(u["username"] for u in res.json())

    assert found("%") == ["wild_percent"]
    assert found("_") == ["wild_percent"]  # Its username has one
    assert found("wild_p") == ["wild_percent"]
