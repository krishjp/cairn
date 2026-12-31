import random
from datetime import datetime


from geoalchemy2.shape import from_shape
from shapely.geometry import LineString
from sqlmodel import Session, select

from app.api.deps import get_current_user
from app.core.config import settings
from tests.conftest import add_hike
from app.main import app
from app.models.models import (
    Activity,
    CanonicalRoute,
    Comparison,
    User,
    UserRouteRating,
)

BASE = f"{settings.API_V1_STR}/ranking"


def _route(session: Session, name: str) -> CanonicalRoute:
    route = CanonicalRoute(name=name, geometry="LINESTRING(0 0, 1 1)")
    session.add(route)
    session.flush()
    return route


def _rating(session: Session, user: User, route: CanonicalRoute, mu=5.0, comment=None):
    rating = UserRouteRating(
        user_id=user.id,
        canonical_route_id=route.id,
        rating_score=mu,
        rating_mu=mu,
        rating_sigma=1.0,
        public_comment=comment,
    )
    session.add(rating)
    add_hike(session, user.id, route.id)
    return rating


def _as_user(user: User):
    app.dependency_overrides[get_current_user] = lambda: user


def test_vote_rejects_same_route(session: Session, client):
    user = User(display_name="Voter", username="vote_same")
    session.add(user)
    session.flush()
    route = _route(session, "Same")
    _rating(session, user, route)
    _as_user(user)

    response = client.post(
        f"{BASE}/vote", params={"winner_id": route.id, "loser_id": route.id}
    )

    assert response.status_code == 400
    assert session.exec(select(Comparison)).all() == []


def test_vote_uninitialized_route_records_no_comparison(session: Session, client):
    user = User(display_name="Voter", username="vote_uninit")
    session.add(user)
    session.flush()
    ranked = _route(session, "Ranked")
    unranked = _route(session, "Unranked")
    _rating(session, user, ranked)
    _as_user(user)

    response = client.post(
        f"{BASE}/vote", params={"winner_id": ranked.id, "loser_id": unranked.id}
    )

    assert response.status_code == 400
    # The comparison must not be added to the session before validation
    assert session.exec(select(Comparison)).all() == []


def test_initialize_rejects_bucket_out_of_range(session: Session, client):
    user = User(display_name="Init", username="init_bucket")
    session.add(user)
    session.flush()
    route = _route(session, "Bucket")
    _as_user(user)

    for bucket in (0, 4):
        response = client.post(
            f"{BASE}/initialize-with-bucket",
            params={"route_id": route.id, "bucket": bucket},
        )
        assert response.status_code == 422


def test_initialize_unknown_route_is_404(session: Session, client):
    user = User(display_name="Init", username="init_missing")
    session.add(user)
    session.flush()
    _as_user(user)

    response = client.post(
        f"{BASE}/initialize-with-bucket",
        params={"route_id": 987654321, "bucket": 2},
    )

    assert response.status_code == 404


def test_initialize_blank_comment_stored_as_none_and_strip(session: Session, client):
    user = User(display_name="Init", username="init_comment")
    session.add(user)
    session.flush()
    blank = _route(session, "Blank")
    padded = _route(session, "Padded")
    for route in (blank, padded):
        add_hike(session, user.id, route.id)
    _as_user(user)

    r1 = client.post(
        f"{BASE}/initialize-with-bucket",
        params={"route_id": blank.id, "bucket": 2, "public_comment": "   "},
    )
    r2 = client.post(
        f"{BASE}/initialize-with-bucket",
        params={"route_id": padded.id, "bucket": 2, "public_comment": "  great  "},
    )

    assert r1.status_code == 200 and r2.status_code == 200
    session.expire_all()
    blank_rating = session.get(UserRouteRating, (user.id, blank.id))
    padded_rating = session.get(UserRouteRating, (user.id, padded.id))
    assert blank_rating.public_comment is None
    assert padded_rating.public_comment == "great"


def test_route_detail_hides_blank_reviews(session: Session, client):
    viewer = User(display_name="Viewer", username="detail_viewer")
    other = User(display_name="Other", username="detail_other")
    session.add_all([viewer, other])
    session.flush()
    route = _route(session, "Detail")
    _rating(session, other, route, comment="Lovely views")
    # Old rows contain "" or whitespace; these must not be listed
    empty_user = User(display_name="Empty", username="detail_empty")
    spaces_user = User(display_name="Spaces", username="detail_spaces")
    session.add_all([empty_user, spaces_user])
    session.flush()
    _rating(session, empty_user, route, comment="")
    _rating(session, spaces_user, route, comment="   ")
    _as_user(viewer)

    response = client.get(f"{BASE}/route/{route.id}")

    assert response.status_code == 200
    reviews = response.json()["reviews"]
    assert [r["text"] for r in reviews["global"]] == ["Lovely views"]
    assert [r["text"] for r in reviews["friends"]] == []


def test_personal_leaderboard_unranked_never_cut_by_limit(session: Session, client):
    user = User(display_name="Hiker", username="leader_user")
    session.add(user)
    session.flush()
    ranked = [_route(session, f"Ranked {i}") for i in range(3)]
    unranked = [_route(session, f"Unranked {i}") for i in range(2)]
    for i, route in enumerate(ranked):
        _rating(session, user, route, mu=3.0 + i)
    for route in ranked + unranked:
        session.add(
            Activity(
                user_id=user.id,
                raw_polyline=from_shape(LineString([(0, 0), (0.1, 0.1)]), srid=4326),
                canonical_route_id=route.id,
            )
        )
    session.flush()
    _as_user(user)

    response = client.get(f"{BASE}/personal-leaderboard", params={"limit": 2})

    assert response.status_code == 200
    routes = response.json()["routes"]
    # limit=2 applies to ranked hikes only; both unranked are still returned
    assert [r["is_ranked"] for r in routes] == [True, True, False, False]
    assert [r["id"] for r in routes[2:]] == [r.id for r in unranked]


def test_trails_with_the_same_score_keep_their_order(session: Session, client):
    user = User(display_name="Hiker", username="same_score_user")
    session.add(user)
    session.flush()
    routes = {name: _route(session, name) for name in ("C", "A", "D", "B")}
    for name, route in routes.items():
        session.add(
            Activity(
                user_id=user.id,
                raw_polyline=from_shape(LineString([(0, 0), (0.1, 0.1)]), srid=4326),
                canonical_route_id=route.id,
            )
        )
        if name in "CA":
            _rating(session, user, route, mu=5.0)
    session.flush()
    _as_user(user)

    response = client.get(f"{BASE}/personal-leaderboard")

    assert [r["name"] for r in response.json()["routes"]] == ["A", "C", "B", "D"]


def test_next_pair_exclude_route_ids(session: Session, client):
    user = User(display_name="Ranker", username="next_pair_user")
    session.add(user)
    session.flush()
    pinned = _route(session, "Pinned")
    opp_b = _route(session, "Opponent B")
    opp_c = _route(session, "Opponent C")
    for route in (pinned, opp_b, opp_c):
        _rating(session, user, route)
    _as_user(user)

    excluded_b = client.get(
        f"{BASE}/next-pair",
        params={"fixed_route_id": pinned.id, "exclude_route_ids": [opp_b.id]},
    )
    assert excluded_b.status_code == 200
    assert excluded_b.json()["route_b"]["id"] == opp_c.id

    excluded_all = client.get(
        f"{BASE}/next-pair",
        params={
            "fixed_route_id": pinned.id,
            "exclude_route_ids": [opp_b.id, opp_c.id],
        },
    )
    assert excluded_all.status_code == 404


def _hiker(session: Session, name: str, scores: list[float]):
    user = User(display_name=name, username=name)
    session.add(user)
    session.flush()
    routes = [_route(session, f"{name} {i}") for i in range(len(scores))]
    for route, mu in zip(routes, scores):
        _rating(session, user, route, mu=mu)
    session.flush()
    _as_user(user)
    return user, routes


def _vote(client, winner, loser):
    response = client.post(
        f"{BASE}/vote", params={"winner_id": winner.id, "loser_id": loser.id}
    )
    assert response.status_code == 200


def _score(session: Session, user: User, route: CanonicalRoute) -> float:
    return session.get(UserRouteRating, (user.id, route.id)).rating_score


def test_surprise_choice_puts_the_winner_on_top(session: Session, client):
    user, (hill, peak) = _hiker(session, "upset", [2.0, 8.5])

    _vote(client, hill, peak)

    assert _score(session, user, hill) > _score(session, user, peak)


def test_every_choice_holds_as_hikes_are_added(session: Session, client):
    user, _ = _hiker(session, "holds", [])
    rng = random.Random(4)
    liking = {}
    for i in range(20):
        route = _route(session, f"holds {i}")
        add_hike(session, user.id, route.id)
        liking[route.id] = rng.random()
        client.post(
            f"{BASE}/initialize-with-bucket",
            params={"route_id": route.id, "bucket": 3 if liking[route.id] > 0.3 else 2},
        )
        while True:
            pair = client.get(
                f"{BASE}/next-pair", params={"fixed_route_id": route.id}
            ).json()
            if "route_b" not in pair:
                break
            ids = [pair["route_a"]["id"], pair["route_b"]["id"]]
            # Now and then the hiker isn't consistent
            ids.sort(key=lambda id: liking[id], reverse=rng.random() < 0.9)
            client.post(
                f"{BASE}/vote", params={"winner_id": ids[0], "loser_id": ids[1]}
            )

    votes = session.exec(select(Comparison).where(Comparison.user_id == user.id)).all()
    ratings = session.exec(
        select(UserRouteRating).where(UserRouteRating.user_id == user.id)
    ).all()
    score = {r.canonical_route_id: r.rating_score for r in ratings}
    assert len(votes) > 30
    assert all(score[v.winner_route_id] > score[v.loser_route_id] for v in votes)
    assert all(0 <= s <= 10 for s in score.values())


def test_next_pair_skips_hikes_already_settled(session: Session, client):
    # The new hike beat the best one, so it beats what that one beat
    _, (new, best, worst) = _hiker(session, "settled", [8.5, 8.4, 8.3])
    _vote(client, best, worst)
    _vote(client, new, best)

    response = client.get(f"{BASE}/next-pair", params={"fixed_route_id": new.id})

    assert response.status_code == 404


def test_changed_answer_replaces_the_old_one(session: Session, client):
    user, (a, b) = _hiker(session, "changed", [5.5, 5.5])
    _vote(client, a, b)
    _vote(client, b, a)

    votes = session.exec(select(Comparison).where(Comparison.user_id == user.id)).all()
    assert [(v.winner_route_id, v.loser_route_id) for v in votes] == [(b.id, a.id)]
    assert _score(session, user, b) > _score(session, user, a)


def test_reranking_in_the_same_bucket_compares_again(session: Session, client):
    user, (a, b, c) = _hiker(session, "rerank", [8.5, 8.4, 8.3])
    _vote(client, a, b)
    _vote(client, a, c)
    before = _score(session, user, a)
    pair = {"fixed_route_id": a.id}
    assert client.get(f"{BASE}/next-pair", params=pair).status_code == 404

    params = {"route_id": a.id, "bucket": 3, "update": True}
    client.post(f"{BASE}/initialize-with-bucket", params=params)
    assert _score(session, user, a) == before  # Closing now loses nothing
    assert client.get(f"{BASE}/next-pair", params=pair).json()["status"] == "COMPARE"

    _vote(client, b, a)
    assert _score(session, user, a) < _score(session, user, b)


def test_changing_only_the_comment(session: Session, client):
    user, (a, b) = _hiker(session, "wording", [8.5, 8.4])
    _vote(client, a, b)
    before = _score(session, user, a)

    url = f"{BASE}/comment/{a.id}"
    assert client.put(url, json={"public_comment": " Icy "}).status_code == 200
    rating = session.get(UserRouteRating, (user.id, a.id))
    assert (rating.public_comment, rating.rating_score) == ("Icy", before)
    assert len(session.exec(select(Comparison)).all()) == 1
    client.put(url, json={"public_comment": ""})
    assert session.get(UserRouteRating, (user.id, a.id)).public_comment is None

    unranked = _route(session, "Never ranked")
    session.flush()
    res = client.put(f"{BASE}/comment/{unranked.id}", json={"public_comment": "x"})
    assert res.status_code == 404


def test_changing_who_sees_it_keeps_the_comment(session: Session, client):
    user, (a,) = _hiker(session, "audience", [7.0])
    rating = session.get(UserRouteRating, (user.id, a.id))
    rating.public_comment = "Windy at the top"
    session.flush()
    url = f"{BASE}/comment/{a.id}"

    for sent in ({"is_private": True}, {"public_comment": None, "is_private": True}):
        assert client.put(url, json=sent).status_code == 200
        assert (rating.public_comment, rating.is_private) == ("Windy at the top", True)

    client.put(url, json={"public_comment": ""})
    assert (rating.public_comment, rating.is_private) == (None, True)


def test_route_detail_counts_every_hike(session: Session, client):
    user, (route,) = _hiker(session, "repeat", [8.5])
    for day in (3, 9):
        add_hike(session, user.id, route.id, start_date=datetime(2026, 5, day))
    add_hike(session, user.id, route.id, is_ignored=True)
    detail = client.get(f"{BASE}/route/{route.id}").json()
    assert detail["times_hiked"] == 3  # One has no date, and the hidden one is left out
    assert detail["last_hiked"] == "2026-05-09T00:00:00"


def test_new_bucket_starts_the_choices_over(session: Session, client):
    user, (a, b, c) = _hiker(session, "mind", [8.5, 8.4, 8.3])
    _vote(client, a, b)
    _vote(client, b, c)

    params = {"route_id": a.id, "update": True}
    client.post(f"{BASE}/initialize-with-bucket", params={**params, "bucket": 1})
    votes = session.exec(select(Comparison)).all()
    assert [(v.winner_route_id, v.loser_route_id) for v in votes] == [(b.id, c.id)]
    assert _score(session, user, a) == 2.0
    pair = client.get(f"{BASE}/next-pair", params={"fixed_route_id": a.id})
    assert pair.json()["status"] == "COMPARE"


def test_one_rating_cannot_top_public_lists(session: Session, client):
    hikers = [User(display_name=f"P{i}", username=f"public_{i}") for i in range(3)]
    session.add_all(hikers)
    session.flush()
    loved_once, liked_often = _route(session, "Once"), _route(session, "Often")
    _rating(session, hikers[0], loved_once, mu=10.0)
    for hiker in hikers:
        _rating(session, hiker, liked_often, mu=7.0)
    session.flush()

    for name in ("leaderboard", "trending"):
        rows = client.get(f"{BASE}/{name}", params={"limit": 100}).json()
        ours = [r["name"] for r in rows if r["id"] in (loved_once.id, liked_often.id)]
        assert ours == ["Often", "Once"]

    # A section goes with its trail when that is hidden
    whole = _route(session, "Whole")
    liked_often.parent_id, liked_often.start_m, liked_often.end_m = whole.id, 0, 500
    whole.is_inactive = True
    session.flush()
    for name in ("leaderboard", "trending"):
        rows = client.get(f"{BASE}/{name}", params={"limit": 100}).json()
        assert liked_often.id not in [r["id"] for r in rows]


def test_route_detail_says_if_it_is_ranked_before_scores_show(session, client):
    _, (route,) = _hiker(session, "early", [8.5])
    detail = client.get(f"{BASE}/route/{route.id}").json()
    assert detail["is_ranked"] is True and detail["personal_rating"] is None
