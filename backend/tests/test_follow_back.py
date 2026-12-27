from datetime import datetime, timedelta

from app.models.models import Follow
from tests.test_flow_fixes import API, as_user, person


def approved(client, session):
    me, fan = person(session, "me"), person(session, "fan")
    me.is_private = True
    session.add(me)
    session.commit()
    as_user(fan)
    client.post(f"{API}/users/follow/{me.id}")
    as_user(me)
    client.post(f"{API}/users/requests/{fan.id}/approve")
    return me, fan


def offered(client):
    found = client.get(f"{API}/users/follow-backs").json()
    return {key: [p["username"] for p in people] for key, people in found.items()}


def test_an_approved_request_offers_following_back_until_it_is_taken(client, session):
    me, fan = approved(client, session)
    assert offered(client) == {"recent": [fan.username], "earlier": []}

    client.post(f"{API}/users/follow/{fan.id}")

    assert offered(client) == {"recent": [], "earlier": []}


def test_after_a_week_it_moves_out_of_the_way(client, session):
    me, fan = approved(client, session)
    follow = session.get(Follow, (fan.id, me.id))
    follow.accepted_at = datetime.utcnow() - timedelta(days=8)
    session.add(follow)
    session.commit()

    assert offered(client) == {"recent": [], "earlier": [fan.username]}


def test_nobody_is_offered_who_never_asked(client, session):
    me, fan = person(session, "me"), person(session, "fan")
    as_user(fan)
    client.post(f"{API}/users/follow/{me.id}")
    as_user(me)

    assert offered(client) == {"recent": [], "earlier": []}
