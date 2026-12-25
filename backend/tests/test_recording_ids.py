"""A recording that is uploaded again, after its first answer was lost."""

import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta

import pytest
from fastapi import HTTPException
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, delete, select

from app.api.deps import get_current_user
from app.api.v1.endpoints import activities as uploads
from app.api.v1.endpoints.ranking import initialize_with_bucket
from app.api.v1.endpoints.strava import promote_activity_to_route, sync_activities
from app.core.db import engine
from app.main import app
from app.models.models import (
    Activity,
    CanonicalRoute,
    Comparison,
    RouteProposal,
    SectionSuggestion,
    StravaAccount,
    User,
    UserRouteRating,
)
from app.services import strava as strava_service
from app.services.account_data import delete_account
from tests.conftest import add_hike

API = "/api/v1"
START = datetime(2026, 5, 1, 9)
ID = uuid.UUID("0123456789abcdef0123456789abcdef")


def north(first: int, last: int) -> list[tuple[float, float]]:
    """Points 0.0005 degrees (about 55 m) apart, a minute each."""
    return [(5.0, 5.0 + i * 0.0005) for i in range(first, last + 1)]


def east(first: int, last: int) -> list[tuple[float, float]]:
    """From where the north trail ends at 40."""
    return [(5.0 + i * 0.0005, 5.02) for i in range(first, last + 1)]


def gpx(points, first=0) -> bytes:
    """`first` is how many points were trimmed off the start."""
    body = "".join(
        f'<trkpt lat="{lat}" lon="{lon}">'
        f"<time>{(START + timedelta(minutes=first + i)).isoformat()}Z</time></trkpt>"
        for i, (lon, lat) in enumerate(points)
    )
    return f'<gpx version="1.1"><trk><trkseg>{body}</trkseg></trk></gpx>'.encode()


WHOLE = north(0, 40) + east(1, 40)


@pytest.fixture
def me(session):
    user = User(display_name="Hiker", username="recording_hiker")
    session.add(user)
    session.flush()
    return user


@pytest.fixture
def trails(session, me):
    """North, then East from its end. Each is about 2.2 km."""
    routes = [
        CanonicalRoute(name="North", geometry="LINESTRING(5 5, 5 5.02)"),
        CanonicalRoute(name="East", geometry="LINESTRING(5 5.02, 5.02 5.02)"),
    ]
    for route in routes:
        session.add(route)
        session.flush()
    return routes


@pytest.fixture
def upload(client):
    def upload(points, first=0, recording_id=ID):
        res = client.post(
            f"{API}/activities/gpx",
            files={"file": ("a.gpx", gpx(points, first))},
            data={"recording_id": recording_id.hex} if recording_id else {},
        )
        assert res.status_code == 200, res.text
        return res.json()

    return upload


def hikes(session):
    session.expire_all()
    return session.exec(select(Activity).where(Activity.part_of_id.is_(None))).all()


def rate(session, user, route, comment="Lovely"):
    session.add(
        UserRouteRating(
            user_id=user.id, canonical_route_id=route.id, public_comment=comment
        )
    )
    session.flush()


def reviews(client, route):
    detail = client.get(f"{API}/ranking/route/{route.id}").json()
    return [review["text"] for review in detail["reviews"]["friends"]]


def test_unchanged_is_one_hike_with_one_answer(session, trails, upload):
    first = upload(north(0, 40))
    again = upload(north(0, 40))

    assert first["route_id"] == trails[0].id
    assert (first["already_logged"], again["already_logged"]) == (False, True)
    assert again["updated"] is False
    assert again["activity"] == first["activity"]
    assert "recording_id" not in first["activity"]
    assert len(hikes(session)) == 1


def test_trimmed_at_either_end_updates_the_hike(session, trails, upload):
    """A drive after the hike kept it from matching."""
    first = upload(WHOLE)
    assert first["route_id"] is None

    end = upload(north(0, 40))
    assert end["updated"] is end["already_logged"] is True
    assert end["route_id"] == trails[0].id
    assert end["activity"]["id"] == first["activity"]["id"]
    assert end["activity"]["distance"] < first["activity"]["distance"] * 0.6
    assert end["activity"]["moving_time"] == 40 * 60

    start = upload(WHOLE[40:], first=40)
    assert start["route_id"] == trails[1].id
    (hike,) = hikes(session)
    assert hike.start_date == START + timedelta(minutes=40)
    assert len(hike.track_times) > 1 and hike.track_times[-1] == hike.moving_time
    assert session.get(SectionSuggestion, hike.id) is None

    # Trimmed too far for either, it waits for the hiker again
    short = upload(north(0, 20))
    assert short["route_id"] is None
    assert short["suggestion"]["trail"]["id"] == trails[0].id


def test_without_an_id_nothing_changes(session, trails, upload):
    upload(WHOLE, recording_id=None)

    end = upload(north(0, 40), recording_id=None)
    assert (end["already_logged"], end["updated"]) == (True, False)
    assert end["route_id"] is None
    start = upload(WHOLE[40:], first=40, recording_id=None)
    assert start["already_logged"] is False
    assert len(hikes(session)) == 2


def test_a_file_of_a_recording_with_an_id_is_the_same_hike(session, trails, upload):
    upload(WHOLE)
    again = upload(north(0, 40), recording_id=None)
    assert (again["already_logged"], again["updated"]) == (True, False)
    assert len(hikes(session)) == 1


def test_uploaded_before_the_app_sent_ids(session, trails, upload):
    upload(WHOLE, recording_id=None)

    assert upload(north(0, 40))["updated"] is True
    (hike,) = hikes(session)
    assert hike.recording_id == ID
    # Now it is known by its id, whatever the start is
    assert upload(WHOLE[40:], first=40)["already_logged"] is True
    assert len(hikes(session)) == 1


def test_a_strava_hike_keeps_its_track(session, me, trails, upload):
    session.add(
        Activity(
            user_id=me.id,
            strava_activity_id=1,
            raw_polyline="LINESTRING(5 5, 5 5.03)",
            start_date=START,
            distance=3300,
        )
    )
    session.commit()

    assert upload(north(0, 40))["updated"] is False
    # Known by its id from now on
    assert upload(WHOLE[40:], first=40)["already_logged"] is True
    assert [h.distance for h in hikes(session)] == [3300]


def test_two_recordings_that_start_together(session, trails, upload):
    upload(north(0, 40))
    assert upload(north(0, 39), recording_id=uuid.uuid4())["already_logged"] is False
    assert len(hikes(session)) == 2


def test_ranked_hike_stays_on_its_trail(client, session, me, trails, upload):
    """Moved, it would take the review with it: nothing else shows it."""
    upload(north(0, 40))
    rate(session, me, trails[0])

    for points, first in ((north(0, 20), 0), (WHOLE[40:], 40)):
        res = upload(points, first)
        assert (res["updated"], res["route_id"]) == (True, trails[0].id)
        assert reviews(client, trails[0]) == ["Lovely"]
    assert hikes(session)[0].start_date == START + timedelta(minutes=40)


def test_moves_if_another_hike_keeps_the_ranking(client, session, me, trails, upload):
    add_hike(session, me.id, trails[0].id)
    rate(session, me, trails[0])
    upload(north(0, 40))

    assert upload(WHOLE[40:], first=40)["route_id"] == trails[1].id
    assert reviews(client, trails[0]) == ["Lovely"]


def test_deleted_ranking_does_not_come_back(client, session, me, trails, upload):
    upload(north(0, 40))
    rate(session, me, trails[0])
    client.delete(f"{API}/ranking/route/{trails[0].id}")

    assert upload(WHOLE[40:], first=40)["route_id"] == trails[1].id
    assert session.exec(select(UserRouteRating)).all() == []


def test_hidden_hike_comes_back_with_its_new_track(client, session, me, trails, upload):
    hike_id = upload(north(0, 40))["activity"]["id"]
    rate(session, me, trails[0])
    client.post(f"{API}/strava/ignore", params={"activity_id": hike_id})
    assert reviews(client, trails[0]) == []

    assert upload(north(0, 20))["activity"]["is_ignored"] is False
    assert reviews(client, trails[0]) == ["Lovely"]


def test_trail_picked_by_hand_stays(client, session, trails, upload):
    hike_id = upload(north(0, 20))["activity"]["id"]
    picked = client.post(f"{API}/activities/{hike_id}/section").json()["route_id"]
    assert upload(north(0, 19))["route_id"] == picked

    # Also when matching had picked another
    other = uuid.uuid4()
    hike_id = upload(WHOLE[40:], first=40, recording_id=other)["activity"]["id"]
    client.post(
        f"{API}/strava/promote",
        params={"activity_id": hike_id, "route_id": trails[0].id},
    )
    res = upload(WHOLE[41:], first=41, recording_id=other)
    assert (res["updated"], res["route_id"]) == (True, trails[0].id)


def test_hike_on_several_trails(client, session, me, trails, upload):
    hike_id = upload(WHOLE)["activity"]["id"]
    ids = [route.id for route in trails]
    chosen = client.post(f"{API}/activities/{hike_id}/trails", json={"trail_ids": ids})
    assert chosen.status_code == 200, chosen.text
    for route in trails:
        rate(session, me, route, route.name)

    def shown():
        board = client.get(f"{API}/ranking/personal-leaderboard").json()["routes"]
        return {r["name"]: r["distance_meters"] for r in board if r["is_ranked"]}

    before = shown()
    assert upload(WHOLE[20:], first=20)["updated"] is True
    after = shown()
    assert after["North"] == pytest.approx(before["North"] / 2, abs=30)
    assert after["East"] == pytest.approx(before["East"], abs=1)
    part = session.exec(select(Activity).where(Activity.part_of_id.is_not(None))).one()
    assert part.start_date == START + timedelta(minutes=20)

    # Even one that the new track doesn't reach keeps its ranking
    upload(north(0, 30))
    assert set(shown()) == {"North", "East"}
    assert sorted(shown().values())[0] == 0
    assert reviews(client, trails[1]) == ["East"]


def test_measured_another_way_since_is_the_same_track(client, session, trails, upload):
    """How distance is counted can change, which must not move anyone's hike."""
    upload(north(0, 40))
    (hike,) = hikes(session)
    hike.distance, hike.canonical_route_id = hike.distance + 50, trails[1].id
    session.commit()

    assert upload(north(0, 40))["updated"] is False
    assert hikes(session)[0].canonical_route_id == trails[1].id


def answer(client, hike_id, answer):
    res = client.post(f"{API}/activities/{hike_id}/off-trail", json={"answer": answer})
    assert res.status_code == 200, res.text
    return res.json()["route_id"]


def test_trimmed_off_a_ranked_trail_says_so(client, session, me, trails, upload):
    first = upload(WHOLE[40:], first=40)
    assert first["off_trail"] == []
    rate(session, me, trails[1])
    hike_id = first["activity"]["id"]
    page = f"{API}/activities/{hike_id}"
    assert client.get(page).json()["off_trail"] is None

    notice = {
        "activity_id": hike_id,
        "trail": {"id": trails[1].id, "name": "East"},
        "is_one_of_several": False,
    }
    assert upload(WHOLE[60:], first=60)["off_trail"] == [notice]
    # Until they answer, also when it is sent once more
    assert upload(WHOLE[60:], first=60)["off_trail"] == [notice]
    assert client.get(page).json()["off_trail"] == notice

    # All of the trail again, so there is nothing to ask
    assert upload(WHOLE[40:], first=40)["off_trail"] == []
    assert client.get(page).json()["off_trail"] is None


def test_off_trail_is_only_the_hikers_business(client, session, me, trails, upload):
    hike_id = upload(north(0, 40))["activity"]["id"]
    rate(session, me, trails[0])
    upload(north(0, 20))
    other = User(display_name="Other", username="off_trail_other")
    session.add(other)
    session.flush()
    app.dependency_overrides[get_current_user] = lambda: other

    assert client.get(f"{API}/activities/{hike_id}").json()["off_trail"] is None
    url = f"{API}/activities/{hike_id}/off-trail"
    assert client.post(url, json={"answer": "keep"}).status_code == 404


def test_keep_it_on_the_trail(client, session, me, trails, upload):
    hike_id = upload(north(0, 40))["activity"]["id"]
    rate(session, me, trails[0])
    upload(north(0, 20))

    assert answer(client, hike_id, "keep") == trails[0].id
    assert answer(client, hike_id, "keep") == trails[0].id
    # Answered, so another tap or a late one can't delete the ranking
    assert answer(client, hike_id, "unrank") == trails[0].id
    assert reviews(client, trails[0]) == ["Lovely"]
    # Trimmed again, it was already off its trail, and they have said what they want
    assert upload(north(0, 19))["off_trail"] == []
    url = f"{API}/activities/{hike_id}/off-trail"
    assert client.post(url, json={"answer": "move"}).status_code == 422


def test_unrank_it(client, session, me, trails, upload):
    hike_id = upload(north(0, 40))["activity"]["id"]
    rate(session, me, trails[0])
    upload(north(0, 20))

    assert answer(client, hike_id, "unrank") is None
    assert answer(client, hike_id, "unrank") is None
    assert session.exec(select(UserRouteRating)).all() == []
    board = client.get(f"{API}/ranking/personal-leaderboard").json()
    (waiting,) = board["unmatched_activities"]
    assert waiting["id"] == hike_id
    assert waiting["suggestion"]["trail"]["id"] == trails[0].id


def test_unranked_hike_goes_to_the_trail_it_is_on(client, session, me, trails, upload):
    hike_id = upload(north(0, 40))["activity"]["id"]
    rate(session, me, trails[0])
    upload(WHOLE[40:], first=40)

    assert answer(client, hike_id, "unrank") == trails[1].id


def test_pick_another_trail(client, session, me, trails, upload):
    hike_id = upload(north(0, 40))["activity"]["id"]
    choices = {"trail_ids": [trails[1].id]}
    url = f"{API}/activities/{hike_id}/trails"
    rate(session, me, trails[0])
    upload(WHOLE[40:], first=40)

    assert client.post(url, json=choices).json() == {"route_ids": [trails[1].id]}
    (hike,) = hikes(session)
    assert (hike.canonical_route_id, hike.is_off_trail) == (trails[1].id, False)
    # The ranking is only hidden, as when a hike is moved in any other way
    assert reviews(client, trails[0]) == []
    assert session.get(UserRouteRating, (me.id, trails[0].id))
    # Moved, it is a hike like any other
    choices = {"trail_ids": [trails[0].id]}
    assert client.post(url, json=choices).status_code in (400, 409)


def test_find_another_trail_by_searching(client, session, me, trails, upload):
    hike_id = upload(north(0, 40))["activity"]["id"]
    rate(session, me, trails[0])
    upload(north(0, 20))
    client.post(
        f"{API}/strava/promote",
        params={"activity_id": hike_id, "route_id": trails[1].id},
    )
    assert hikes(session)[0].is_off_trail is False


def test_deleting_the_ranking_elsewhere_settles_it(client, session, me, trails, upload):
    upload(north(0, 40))
    rate(session, me, trails[0])
    upload(north(0, 20))
    client.delete(f"{API}/ranking/route/{trails[0].id}")
    assert hikes(session)[0].is_off_trail is False


def test_one_of_several_trails_trimmed_off(client, session, me, trails, upload):
    hike_id = upload(WHOLE)["activity"]["id"]
    ids = [route.id for route in trails]
    client.post(f"{API}/activities/{hike_id}/trails", json={"trail_ids": ids})
    for route in trails:
        rate(session, me, route, route.name)

    (notice,) = upload(north(0, 40))["off_trail"]
    assert notice["trail"]["name"] == "East" and notice["is_one_of_several"]

    # The other trail is left as it is
    assert answer(client, notice["activity_id"], "unrank") == trails[1].id
    ratings = session.exec(select(UserRouteRating.canonical_route_id)).all()
    assert ratings == [trails[0].id]
    assert reviews(client, trails[0]) == ["North"]


def test_moving_one_of_several_trails(client, session, me, trails, upload):
    """It shows what was on the trail it is on now, not on the one it was on."""
    halfway = CanonicalRoute(name="Halfway", geometry="LINESTRING(5 5, 5 5.01)")
    session.add(halfway)
    session.flush()
    hike_id = upload(WHOLE)["activity"]["id"]
    ids = [route.id for route in trails]
    client.post(f"{API}/activities/{hike_id}/trails", json={"trail_ids": ids})
    part = session.exec(select(Activity).where(Activity.part_of_id.is_not(None))).one()

    params = {"activity_id": part.id, "route_id": halfway.id}
    assert client.post(f"{API}/strava/promote", params=params).status_code == 200

    page = client.get(f"{API}/activities/{part.id}").json()
    assert page["trail"]["name"] == "Halfway"
    assert page["distance"] == pytest.approx(1113, abs=40)
    assert page["moving_time"] == pytest.approx(20 * 60, abs=60)


def test_named_route(client, session, trails, upload):
    away = [(6.0 + lon, lat) for lon, lat in north(0, 60)]
    hike_id = upload(away)["activity"]["id"]
    url = f"{API}/activities/{hike_id}/proposal"
    assert client.put(url, json={"name": "Secret Ridge"}).status_code == 200

    # On a trail nobody would see the name any more, so the trail is only offered
    res = upload(north(0, 40))
    assert res["updated"] is True and res["route_id"] is None
    assert res["suggestion"]["trail"]["id"] == trails[0].id
    waiting = client.get(f"{API}/admin/proposals").json()["items"]
    assert [p["name"] for p in waiting] == ["Secret Ridge"]
    assert waiting[0]["length_m"] < 2000

    # Too short to publish: the hiker is told, and an admin isn't asked
    upload(north(0, 5))
    proposal = session.get(RouteProposal, uuid.UUID(hike_id))
    assert (proposal.name, proposal.status) == ("Secret Ridge", "declined")
    assert "too short" in proposal.note
    assert client.get(f"{API}/admin/proposals").json()["total"] == 0


def test_approved_route_keeps_its_hike(client, session, trails, upload):
    away = [(6.0 + lon, lat) for lon, lat in north(0, 60)]
    hike_id = upload(away)["activity"]["id"]
    client.put(f"{API}/activities/{hike_id}/proposal", json={"name": "Secret Ridge"})
    res = client.post(
        f"{API}/admin/proposals/{hike_id}/approve", json={"name": "Secret Ridge"}
    )
    assert res.status_code == 200, res.text
    route_id = hikes(session)[0].canonical_route_id
    assert route_id

    assert upload(away[:20])["route_id"] == route_id


def test_another_hiker_with_the_same_id(session, me, trails, upload):
    mine = upload(north(0, 40))
    before = session.get(Activity, uuid.UUID(mine["activity"]["id"])).model_dump()
    other = User(display_name="Other", username="recording_other")
    session.add(other)
    session.flush()
    app.dependency_overrides[get_current_user] = lambda: other

    theirs = upload(WHOLE[40:], first=40)

    assert theirs["already_logged"] is False
    assert theirs["activity"]["user_id"] == str(other.id)
    session.expire_all()
    after = session.get(Activity, uuid.UUID(mine["activity"]["id"])).model_dump()
    assert {k: str(v) for k, v in after.items()} == {
        k: str(v) for k, v in before.items()
    }


def test_id_is_unique_per_hiker(session, me):
    for _ in range(2):
        session.add(
            Activity(
                user_id=me.id, recording_id=ID, raw_polyline="LINESTRING(5 5, 5 5.01)"
            )
        )
    with pytest.raises(IntegrityError):
        session.flush()


def test_id_must_be_a_uuid(client, session, me):
    for bad in ("7", "x" * 5000):
        res = client.post(
            f"{API}/activities/gpx",
            files={"file": ("a.gpx", gpx(north(0, 40)))},
            data={"recording_id": bad},
        )
        assert res.status_code == 400
    assert hikes(session) == []


# --- At the same moment. These need real transactions, so they clean up after ---


@pytest.fixture
def real():
    """A saved hiker and two trails, and a way to run calls as them side by side."""
    with Session(engine) as session:
        user = User(display_name="Both", username=f"both_{uuid.uuid4().hex[:8]}")
        routes = [
            CanonicalRoute(name="North", geometry="LINESTRING(5 5, 5 5.02)"),
            CanonicalRoute(name="East", geometry="LINESTRING(5 5.02, 5.02 5.02)"),
        ]
        session.add_all([user, *routes])
        session.commit()
        user_id, route_ids = user.id, [r.id for r in routes]

    def together(*calls):
        barrier = threading.Barrier(len(calls))

        def run(call):
            with Session(engine) as session:
                user = session.get(User, user_id)
                barrier.wait()
                return call(user, session)

        with ThreadPoolExecutor(len(calls)) as pool:
            return [f.result(60) for f in [pool.submit(run, c) for c in calls]]

    yield user_id, route_ids, together
    with Session(engine) as session:
        delete_account(session.get(User, user_id), session)
        session.exec(delete(CanonicalRoute).where(CanonicalRoute.id.in_(route_ids)))
        session.commit()


def sending(points, first=0):
    upload = uploads.GpxUpload(gpx(points, first), ID)
    return lambda user, session: uploads.upload_gpx(upload, user, session)


def test_uploads_at_the_same_moment(real):
    user_id, route_ids, together = real
    for _ in range(5):
        # Ends that differ, so that whichever comes last changes the hike
        results = together(
            sending(WHOLE), sending(north(0, 40)), sending(WHOLE[40:], 40)
        )
        assert len({str(r["activity"]["id"]) for r in results}) == 1
        with Session(engine) as session:
            hike = session.exec(
                select(Activity).where(Activity.user_id == user_id)
            ).one()
            # The track and the trail come from the same upload
            if hike.distance > 3000:
                assert hike.canonical_route_id is None
            else:
                trimmed_end = hike.start_date == START
                assert hike.canonical_route_id == route_ids[0 if trimmed_end else 1]


def test_same_upload_at_the_same_moment(real):
    user_id, route_ids, together = real
    results = together(*[sending(north(0, 40))] * 4)
    assert sorted(r["already_logged"] for r in results) == [False, True, True, True]
    assert {r["route_id"] for r in results} == {route_ids[0]}


def test_choosing_trails_during_an_upload(real):
    user_id, route_ids, together = real
    for _ in range(5):
        (first,) = together(sending(WHOLE))
        hike_id = first["activity"]["id"]
        choices = uploads.TrailChoices(trail_ids=route_ids)
        together(
            sending(WHOLE[1:], 1),
            lambda user, session: uploads.choose_trails(
                hike_id, choices, user, session
            ),
        )
        with Session(engine) as session:
            mine = session.exec(
                select(Activity).where(Activity.user_id == user_id)
            ).all()
            assert {a.canonical_route_id for a in mine} == set(route_ids)
            assert {a.start_date for a in mine} == {START + timedelta(minutes=1)}
            session.exec(delete(Activity).where(Activity.user_id == user_id))
            session.commit()


def test_ranking_during_an_upload(real):
    """The upload either sees the ranking and stays, or moves the hike before it."""
    user_id, route_ids, together = real

    def rank(user, session):
        try:
            return initialize_with_bucket(
                route_ids[0], 3, None, None, False, session, user
            )
        except HTTPException as e:
            return e.status_code

    for _ in range(5):
        together(sending(north(0, 40)))
        together(sending(WHOLE[40:], 40), rank)
        with Session(engine) as session:
            hike = session.exec(
                select(Activity).where(Activity.user_id == user_id)
            ).one()
            rating = session.exec(
                select(UserRouteRating).where(UserRouteRating.user_id == user_id)
            ).first()
            assert hike.canonical_route_id == route_ids[0 if rating else 1]
            for model in (Activity, UserRouteRating, Comparison):
                session.exec(delete(model).where(model.user_id == user_id))
            session.commit()


def test_moving_a_hike_while_its_recording_is_sent_again(real):
    """Moved by a request that had read the hike before it was trimmed off its trail."""
    user_id, route_ids, together = real
    (first,) = together(sending(north(0, 40)))
    hike_id = first["activity"]["id"]
    with Session(engine) as session:
        session.add(UserRouteRating(user_id=user_id, canonical_route_id=route_ids[0]))
        session.commit()

    with Session(engine) as late:
        as_read = late.get(Activity, hike_id)
        together(sending(WHOLE[40:], 40))
        assert as_read.is_off_trail is False
        promote_activity_to_route(hike_id, route_ids[1], late, late.get(User, user_id))

    with Session(engine) as session:
        hike = session.get(Activity, hike_id)
        assert (hike.canonical_route_id, hike.is_off_trail) == (route_ids[1], False)


def test_picking_a_trail_during_a_strava_sync(real, monkeypatch):
    user_id, route_ids, together = real
    with Session(engine) as session:
        session.add(
            StravaAccount(
                strava_id=uuid.uuid4().int >> 98,
                user_id=user_id,
                access_token="t",
                expires_at=2**31 - 1,
            )
        )
        hike = Activity(
            user_id=user_id,
            strava_activity_id=1,
            sport_type="Hike",
            raw_polyline="LINESTRING(5 5, 5 5.02)",
        )
        session.add(hike)
        session.commit()
        hike_id = hike.id

    class PickedMeanwhile(dict):
        """What Strava says of the hike. The sync has read our row when it uses this."""

        def get(self, key, default=None):
            if key == "comment_count":
                with Session(engine) as other:
                    hiker = other.get(User, user_id)
                    promote_activity_to_route(hike_id, route_ids[1], other, hiker)
            return super().get(key, default)

    found = [PickedMeanwhile(id=1, kudos_count=3)]
    monkeypatch.setattr(strava_service, "get_recent_activities", lambda _: found)
    together(lambda user, session: sync_activities(session, user))

    with Session(engine) as session:
        hike = session.get(Activity, hike_id)
        assert (hike.canonical_route_id, hike.reactions_count) == (route_ids[1], 3)
