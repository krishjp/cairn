"""Requests about people and bookmarks that arrive at the same moment."""

import asyncio
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, delete, select

from app.api.v1.endpoints import users
from app.core.db import engine
from app.core.security import create_access_token
from app.main import app
from app.models.models import Bookmark, CanonicalRoute, Follow, User
from app.services.account_data import delete_account

API = "/api/v1"
ROUNDS = 5


class Hiker:
    def __init__(self, user: User):
        self.id = user.id
        self.headers = {"Authorization": f"Bearer {create_access_token(user.id)}"}

    def post(self, path, **options):
        return ("POST", path, {"headers": self.headers, **options})

    def delete(self, path):
        return ("DELETE", path, {"headers": self.headers})

    def patch(self, **changes):
        return ("PATCH", "/users/me", {"headers": self.headers, "json": changes})


@pytest.fixture
def people():
    """Two hikers saved for real, since each request needs its own transaction."""
    with Session(engine) as session:
        saved = [
            User(display_name="P", username=f"parallel_{uuid.uuid4().hex[:8]}")
            for _ in range(2)
        ]
        session.add_all(saved)
        session.commit()
        hikers = [Hiker(user) for user in saved]
    yield hikers
    with Session(engine) as session:
        for hiker in hikers:
            delete_account(session.get(User, hiker.id), session)


def together(*requests) -> list[httpx.Response]:
    """Sends the requests at once. An unexpected error comes back as a 500."""
    client = TestClient(app, raise_server_exceptions=False)
    barrier = threading.Barrier(len(requests))

    def send(request):
        method, path, options = request
        barrier.wait()
        return client.request(method, API + path, **options)

    with ThreadPoolExecutor(len(requests)) as pool:
        return list(pool.map(send, requests))


def statuses(responses) -> list[int]:
    return sorted(r.status_code for r in responses)


def set_up(ana, ben, status=None, is_private=False):
    """Ana's follow of Ben, or none, and whether Ben is private."""
    with Session(engine) as session:
        session.exec(delete(Follow).where(Follow.follower_id == ana.id))
        session.get(User, ben.id).is_private = is_private
        if status:
            session.add(Follow(follower_id=ana.id, followed_id=ben.id, status=status))
        session.commit()


def follow_status(ana, ben):
    with Session(engine) as session:
        follow = session.get(Follow, (ana.id, ben.id))
        return follow and follow.status


def test_handlers_do_not_block_the_event_loop():
    for route in users.router.routes:
        assert not asyncio.iscoroutinefunction(route.endpoint), route.path


def test_others_are_served_while_one_waits_for_a_lock(people):
    ana, ben = people

    async def run():
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://t") as http:
            with Session(engine) as session:
                session.exec(select(User).where(User.id == ben.id).with_for_update())
                follow = asyncio.create_task(
                    http.post(f"{API}/users/follow/{ben.id}", headers=ana.headers)
                )
                await asyncio.sleep(0.3)
                health = await asyncio.wait_for(http.get("/health"), 5)
                assert not follow.done()
            return health, await asyncio.wait_for(follow, 5)

    health, follow = asyncio.run(run())
    assert health.status_code == follow.status_code == 200


@pytest.mark.parametrize("is_private,status", [(False, "accepted"), (True, "pending")])
def test_following_twice(people, is_private, status):
    ana, ben = people
    for _ in range(ROUNDS):
        set_up(ana, ben, is_private=is_private)
        found = together(*[ana.post(f"/users/follow/{ben.id}")] * 6)
        assert [r.json() for r in found] == [{"status": status}] * 6
        assert follow_status(ana, ben) == status


def test_following_each_other(people):
    ana, ben = people
    for _ in range(ROUNDS):
        set_up(ana, ben)
        set_up(ben, ana)
        found = together(
            *[ana.post(f"/users/follow/{ben.id}")] * 3,
            *[ben.post(f"/users/follow/{ana.id}")] * 3,
        )
        assert statuses(found) == [200] * 6


def test_unfollowing_and_removing_twice(people):
    ana, ben = people
    for _ in range(ROUNDS):
        set_up(ana, ben, "accepted")
        found = together(
            *[ana.post(f"/users/unfollow/{ben.id}")] * 3,
            *[ben.delete(f"/users/followers/{ana.id}")] * 3,
        )
        assert statuses(found) == [200] * 6
        assert follow_status(ana, ben) is None


def test_a_request_is_answered_once(people):
    """Approved or rejected, whichever comes first, and the rest hear it is gone."""
    ana, ben = people
    for _ in range(ROUNDS):
        set_up(ana, ben, "pending", is_private=True)
        found = together(
            *[ben.post(f"/users/requests/{ana.id}/approve")] * 3,
            *[ben.post(f"/users/requests/{ana.id}/reject")] * 3,
        )
        assert statuses(found) == [200] + [404] * 5
        done = next(r for r in found if r.status_code == 200).json()["message"]
        kept = "accepted" if done == "Request approved." else None
        assert follow_status(ana, ben) == kept


def test_approving_a_request_that_is_cancelled(people):
    ana, ben = people
    for _ in range(ROUNDS):
        set_up(ana, ben, "pending", is_private=True)
        cancel, approve = together(
            ana.post(f"/users/unfollow/{ben.id}", params={"pending_only": True}),
            ben.post(f"/users/requests/{ana.id}/approve"),
        )
        assert cancel.status_code == 200
        is_kept = cancel.json()["status"] == "accepted"
        assert approve.status_code == (200 if is_kept else 404)
        assert follow_status(ana, ben) == ("accepted" if is_kept else None)


def test_going_private_and_public(people):
    """Whatever the order, a private account has no follower nobody approved."""
    ana, ben = people
    for i in range(3 * ROUNDS):
        was_private = i % 2 == 0
        set_up(ana, ben, "pending" if was_private else "accepted", was_private)
        found = together(
            ben.patch(is_private=True),
            ben.patch(is_private=False),
            ana.post(f"/users/follow/{ben.id}"),
        )
        assert statuses(found) == [200] * 3
        with Session(engine) as session:
            is_private = session.get(User, ben.id).is_private
        assert follow_status(ana, ben) == ("pending" if is_private else "accepted")


def test_a_change_made_since_the_account_was_read(people):
    """It went private just before another request, which read it as public, goes on."""
    ana, ben = people
    set_up(ana, ben, "accepted")
    with Session(engine) as late:
        as_read = late.get(User, ben.id)
        assert statuses(together(ben.patch(is_private=True))) == [200]
        assert follow_status(ana, ben) == "pending"
        changes = users.UserUpdate(is_private=False)
        assert users.update_my_profile(changes, as_read, late)["is_private"] is False
    with Session(engine) as session:
        assert session.get(User, ben.id).is_private is False
    assert follow_status(ana, ben) == "accepted"


def test_bookmarking_twice(people):
    """The button is a switch, so a second press at the same moment undoes the first."""
    ana, _ = people
    with Session(engine) as session:
        route = CanonicalRoute(name="Parallel", geometry="LINESTRING(5 5, 5 5.02)")
        session.add(route)
        session.commit()
        route_id = route.id
    try:
        for _ in range(ROUNDS):
            found = together(*[ana.post(f"/routes/bookmark/{route_id}")] * 4)
            assert sorted(r.json()["status"] for r in found) == (
                ["bookmarked"] * 2 + ["unbookmarked"] * 2
            )
    finally:
        with Session(engine) as session:
            session.exec(
                delete(Bookmark).where(Bookmark.canonical_route_id == route_id)
            )
            session.exec(delete(CanonicalRoute).where(CanonicalRoute.id == route_id))
            session.commit()
