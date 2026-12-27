"""
A review for each hike, and the one score of a trail that comes from them.

Each review has a score of its own that isn't shown: it starts at its level, and the
choices made right after writing it move it. The trail's score is the average of these
over the hiker's shown hikes on the trail, so adding or removing a review needs no new
choices. The rating keeps the text of the latest review, for lists that show one.
"""

import math
import uuid
from datetime import datetime
from typing import Optional

from sqlmodel import Session, select

from app.models.models import Activity, HikeReview, User, UserRouteRating
from app.services.ranking_service import (
    Choices,
    assign_bucket_label,
    drop_score,
    forget_choices,
)


def reviews_of(
    user_id: uuid.UUID, route_id: int, session: Session
) -> list[tuple[HikeReview, Activity]]:
    """The reviews of someone's shown hikes on a trail, latest written first."""
    return session.exec(
        select(HikeReview, Activity)
        .join(Activity, Activity.id == HikeReview.activity_id)
        .where(
            Activity.user_id == user_id,
            Activity.canonical_route_id == route_id,
            Activity.is_ignored.is_(False),
        )
        .order_by(HikeReview.reviewed_at.desc(), Activity.id)
    ).all()


def value_of(review: HikeReview) -> float:
    return review.score if review.placed_score is None else review.placed_score


def average(reviews: list[tuple[HikeReview, Activity]]) -> Optional[float]:
    if not reviews:
        return None
    return sum(value_of(review) for review, _ in reviews) / len(reviews)


def averages(user_id: uuid.UUID, route_ids, session: Session) -> dict:
    """What the reviews of these trails average now, to `settle` after a change."""
    return {
        route_id: average(reviews_of(user_id, route_id, session))
        for route_id in route_ids
        if route_id is not None
    }


def settle(user_id: uuid.UUID, before: dict, session: Session) -> None:
    """
    Brings scores up to date after reviews or hikes changed, given the `averages` from
    before. A new average replaces the score and the choices made about the trail.
    The caller commits.
    """
    session.flush()
    for route_id, old in before.items():
        rating = session.get(UserRouteRating, (user_id, route_id))
        if not rating:
            continue
        reviews = reviews_of(user_id, route_id, session)
        new = average(reviews)
        if new is None:
            if old is not None:  # The text and the choices went with the review
                rating.public_comment = None
                forget_choices(user_id, route_id, session)
            continue
        if old is None:  # No review to compare with, only the score
            changed = assign_bucket_label(rating.rating_score) != assign_bucket_label(
                new
            )
        else:
            changed = not math.isclose(old, new)
        if changed:
            rating.rating_sigma = 1.0
            forget_choices(user_id, route_id, session)
        if changed or old is None:
            rating.rating_score = rating.rating_mu = new
        rating.public_comment = reviews[0][0].public_comment
        session.add(rating)


def write_review(
    activity: Activity,
    level: float,
    comment: Optional[str],
    session: Session,
    start: Optional[float] = None,
) -> None:
    """
    Adds or replaces the review of a hike. The caller settles and commits.

    A hike reviewed again at the same level stays where it was. A new one starts where
    the hiker's other hikes of the trail at that level are, or else at `start`, so that
    saying the same of it doesn't pull the trail's score down before any choice.
    """
    review = session.get(HikeReview, activity.id)
    if not review or review.score != level:
        alike = [
            value_of(other)
            for other, _ in reviews_of(
                activity.user_id, activity.canonical_route_id, session
            )
            if other.score == level and other.activity_id != activity.id
        ]
        placed = sum(alike) / len(alike) if alike else start
        review = review or HikeReview(activity_id=activity.id)
        review.placed_score = level if placed is None else placed
    review.score, review.public_comment = level, comment
    review.reviewed_at = datetime.utcnow()
    session.add(review)


def vote(
    user: User,
    winner_id: int,
    loser_id: int,
    pinned_id: Optional[int],
    session: Session,
) -> None:
    """
    Takes a choice between two trails. For the trail being placed, it is about the hike
    just reviewed, and moves that review's score alone. The other trail moves as a whole.
    """
    ratings = {
        route_id: session.get(UserRouteRating, (user.id, route_id))
        for route_id in (winner_id, loser_id)
    }
    written = {route_id: reviews_of(user.id, route_id, session) for route_id in ratings}
    placing = {}
    for route_id, rating in ratings.items():
        if pinned_id not in (None, route_id):
            continue
        for review, activity in written[route_id]:
            if activity.id == rating.placing_activity_id:
                placing[route_id] = review

    choices = Choices(
        user, session, {route_id: value_of(r) for route_id, r in placing.items()}
    )
    choices.choose(winner_id, loser_id)

    for route_id, rating in ratings.items():
        reviews = written[route_id]
        if not reviews:
            continue
        score = choices.scores[route_id]
        if route_id in placing:
            placing[route_id].placed_score = score
        else:
            moved = score - average(reviews)
            for review, _ in reviews:
                review.placed_score = max(0.0, min(10.0, value_of(review) + moved))
        rating.rating_score = rating.rating_mu = average(reviews)


def delete_review(user: User, activity: Activity, session: Session) -> None:
    """
    Drops the review of one hike and works the trail's score out from the others. With
    none left to show, the trail is not ranked any more. The caller commits.
    """
    review = session.get(HikeReview, activity.id)
    if not review:
        return
    route_id = activity.canonical_route_id
    before = averages(user.id, [route_id], session)
    session.delete(review)
    session.flush()
    if route_id is None:
        return
    if reviews_of(user.id, route_id, session):
        settle(user.id, before, session)
    else:
        drop_score(user.id, route_id, session)
