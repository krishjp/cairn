"""
A review for each hike, and the one score of a trail that comes from them.

The score starts as the average of the reviews of the hiker's shown hikes on the trail.
Choices between trails then move it, until that average changes. The rating keeps the
text of the latest review, for lists that show one.
"""

import math
import uuid
from datetime import datetime
from typing import Optional

from sqlmodel import Session, select

from app.models.models import Activity, HikeReview, User, UserRouteRating
from app.services.ranking_service import (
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


def average(reviews: list[tuple[HikeReview, Activity]]) -> Optional[float]:
    if not reviews:
        return None
    return sum(review.score for review, _ in reviews) / len(reviews)


def score_of(review: HikeReview, rating: UserRouteRating, mean: float) -> float:
    """
    A review's score as shown: moved as far as choices moved the trail's score, so
    that a trail with one review shows the same number for both.
    """
    return max(0.0, min(10.0, review.score + rating.rating_score - mean))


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
            if old is not None:  # The text went with its review
                rating.public_comment = None
            continue
        if old is None:  # No review to compare with, only the score
            changed = assign_bucket_label(rating.rating_score) != assign_bucket_label(
                new
            )
        else:
            changed = not math.isclose(old, new)
        if changed:
            rating.rating_score = rating.rating_mu = new
            rating.rating_sigma = 1.0
            forget_choices(user_id, route_id, session)
        rating.public_comment = reviews[0][0].public_comment
        session.add(rating)


def write_review(
    activity: Activity, score: float, comment: Optional[str], session: Session
) -> None:
    """Adds or replaces the review of a hike. The caller settles and commits."""
    review = session.get(HikeReview, activity.id) or HikeReview(activity_id=activity.id)
    review.score, review.public_comment = score, comment
    review.reviewed_at = datetime.utcnow()
    session.add(review)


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
