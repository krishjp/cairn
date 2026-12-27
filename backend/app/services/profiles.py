"""What one hiker's page shows another. A private account's hikes are for its followers."""

from sqlalchemy import func
from sqlalchemy.orm import aliased
from sqlmodel import Session, select

from app.models.models import (
    Activity,
    CanonicalRoute,
    Follow,
    HikeReview,
    User,
    UserRouteRating,
    as_utc,
)
from app.services.hike_page import maps_of
from app.services.ranking_service import can_see_scores, is_live, visible_to
from app.services.review_photos import avatar_urls, hiker_photos
from app.services.reviews import average, reviews_of, score_of

MOST_REVIEWS = 30


def describe_profile(user: User, viewer: User, session: Session) -> dict:
    is_me = user.id == viewer.id
    mine = None if is_me else session.get(Follow, (viewer.id, user.id))
    theirs = None if is_me else session.get(Follow, (user.id, viewer.id))
    status = mine.status if mine else None
    can_view = is_me or not user.is_private or status == "accepted"

    def count(column) -> int:
        return session.exec(
            select(func.count()).where(column == user.id, Follow.status == "accepted")
        ).one()

    page = {
        "id": user.id,
        "display_name": user.display_name,
        "username": user.username,
        "avatar": avatar_urls([user.id], session).get(user.id),
        "is_me": is_me,
        "is_private": user.is_private,
        "follow_status": status,
        "follows_me": bool(theirs and theirs.status == "accepted"),
        "followers": count(Follow.followed_id),
        "following": count(Follow.follower_id),
        "can_view": can_view,
        "followed_by": [],
        "trails": [],
        "reviews": [],
        "photos": [],
    }
    if not can_view:
        return page
    if not is_me:
        page["followed_by"] = _known_followers(user, viewer, session)
    # Their own scores stay hidden until they have ranked enough hikes
    shows_scores = not is_me or can_see_scores(viewer, session)
    page["trails"] = _trails(user, viewer, shows_scores, session)
    page["reviews"] = _reviews(user, viewer, shows_scores, session)
    page["photos"] = hiker_photos(user, viewer.id, session)
    return page


def _known_followers(user: User, viewer: User, session: Session) -> list[str]:
    """The names of those the viewer follows who follow this person."""
    mine, theirs = aliased(Follow), aliased(Follow)
    return session.exec(
        select(func.coalesce(User.display_name, User.username))
        .join(mine, mine.followed_id == User.id)
        .join(theirs, theirs.follower_id == User.id)
        .where(
            mine.follower_id == viewer.id,
            mine.status == "accepted",
            theirs.followed_id == user.id,
            theirs.status == "accepted",
        )
        .order_by(User.display_name, User.id)
    ).all()


def _trails(user: User, viewer: User, shows_scores: bool, session: Session) -> list:
    rows = session.exec(
        select(UserRouteRating, CanonicalRoute.name)
        .join(CanonicalRoute, CanonicalRoute.id == UserRouteRating.canonical_route_id)
        .where(UserRouteRating.user_id == user.id, is_live(), visible_to(viewer.id))
        .order_by(UserRouteRating.rating_score.desc(), CanonicalRoute.name)
    ).all()
    return [
        {
            "route_id": rating.canonical_route_id,
            "name": name,
            "rating": round(rating.rating_score, 2) if shows_scores else None,
            "is_private": rating.is_private,
        }
        for rating, name in rows
    ]


def _reviews(user: User, viewer: User, shows_scores: bool, session: Session) -> list:
    rows = session.exec(
        select(HikeReview, Activity, UserRouteRating, CanonicalRoute.name)
        .join(Activity, Activity.id == HikeReview.activity_id)
        .join(CanonicalRoute, CanonicalRoute.id == Activity.canonical_route_id)
        .join(
            UserRouteRating,
            (UserRouteRating.user_id == Activity.user_id)
            & (UserRouteRating.canonical_route_id == Activity.canonical_route_id),
        )
        .where(
            Activity.user_id == user.id,
            Activity.is_ignored.is_(False),
            func.btrim(HikeReview.public_comment, " \t\r\n") != "",
            visible_to(viewer.id),
        )
        .order_by(HikeReview.reviewed_at.desc(), HikeReview.activity_id)
        .limit(MOST_REVIEWS)
    ).all()
    maps = maps_of([activity.id for _, activity, _, _ in rows], viewer.id, session)
    written: dict = {}
    result = []
    for review, activity, rating, name in rows:
        route_id = activity.canonical_route_id
        if route_id not in written:
            written[route_id] = average(reviews_of(user.id, route_id, session))
        score = score_of(review, rating, written[route_id])
        result.append(
            {
                "activity_id": activity.id,
                "trail": name,
                "text": review.public_comment,
                "date": as_utc(review.reviewed_at),
                "rating": round(score, 2) if shows_scores else None,
                "has_map": maps.get(activity.id, False),
                "is_private": rating.is_private,
            }
        )
    return result
