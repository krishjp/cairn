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
