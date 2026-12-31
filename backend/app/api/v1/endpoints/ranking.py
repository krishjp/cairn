from fastapi import APIRouter, Body, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import case
from sqlalchemy.orm import aliased
from sqlmodel import Session, select, func, text, or_
from sqlmodel import update as change_rows
from typing import Annotated, List, Optional
from app.core.client_ip import client_ip
from app.core.db import get_session
from app.models.models import (
    ReviewPhoto,
    CanonicalRoute,
    Activity,
    User,
    UserRouteRating,
    Bookmark,
    Follow,
    Comparison,
    HikeReview,
    RouteProposal,
    ROUTE_UNSENT,
    activity_fields,
    as_utc,
    hiked_on_trail,
    start_of,
)
import random
import math
import uuid
from datetime import datetime
from app.api.deps import get_current_user
from app.services.review_photos import (
    offer_cover,
    photos_by_hike,
    photos_by_trail,
    public_photos,
)
from app.services.blocking import blocked_with
from app.services.content_filter import REFUSAL, is_refused
from app.services.elevation import elevation_of, elevation_profile
from app.services.hike_page import maps_of, reviewed_hikes
from app.services.reviews import (
    average,
    delete_review,
    reviews_of,
    value_of,
    vote,
    settle,
    write_review,
)
from app.services.ranking_service import (
    PUBLIC_LIST_MIN,
    Choices,
    calculate_match_quality,
    assign_bucket_label,
    can_see_scores,
    delete_rating,
    forget_choices,
    hikes_until_scores,
    is_lapsed,
    is_live,
    lock_user,
    public_ratings,
    public_ratings_query,
    visible_to,
)
from app.services.matching import describe_suggestion
from app.services.notices import closed_routes, notices_for
from app.services.proposals import proposal_fields
from app.services.sections import line_facts, trail_length

router = APIRouter()

MAX_REVIEW_LENGTH = 2000


class Review(BaseModel):
    public_comment: Optional[str] = Field(default=None, max_length=MAX_REVIEW_LENGTH)
    # Whether only friends see it. Left out, it stays, or starts as the account is
    is_private: Optional[bool] = None


@router.get("/leaderboard")
def get_leaderboard(
    limit: int = Query(20, ge=1, le=100), session: Session = Depends(get_session)
):
    """
    Get the global leaderboard of trails.
    Calculates average scores across ALL users.
    """
    return [
        {
            **route.model_dump(exclude=ROUTE_UNSENT),
            "global_rating": round(score, 2),
            "total_ratings": count,
        }
        for route, score, count in _top_rated(limit, session)
    ]


def _top_rated(limit: int, session: Session) -> list:
    """
    Trails with a public score as (route, score, ratings): best first, those with
    enough ratings before the rest.
    """
    ratings, parent = public_ratings_query().subquery(), aliased(CanonicalRoute)
    return session.exec(
        select(CanonicalRoute, ratings.c.score, ratings.c.count)
        .join(ratings, ratings.c.route_id == CanonicalRoute.id)
        .outerjoin(parent, parent.id == CanonicalRoute.parent_id)
        .where(
            ratings.c.score.is_not(None),
            CanonicalRoute.is_inactive.is_not(True),
            parent.is_inactive.is_not(True),
        )
        .order_by(
            (ratings.c.count >= PUBLIC_LIST_MIN).desc(),
            ratings.c.score.desc(),
            CanonicalRoute.id,
        )
        .limit(limit)
    ).all()


# Simple in-memory ratelimit for public endpoints
trending_ratelimit = {}


@router.get("/trending")
def get_trending_routes(
    request: Request,
    limit: int = Query(3, ge=1, le=100),
    session: Session = Depends(get_session),
):
    """
    Get trending trails for the public landing page.
    Ratelimited by IP.
    """
    visitor = client_ip(request)
    now = datetime.utcnow()

    # 30 requests per minute
    if visitor in trending_ratelimit:
        last_req, count = trending_ratelimit[visitor]
        if (now - last_req).total_seconds() < 60:
            if count >= 30:
                raise HTTPException(status_code=429, detail="Too many requests")
            trending_ratelimit[visitor] = (last_req, count + 1)
        else:
            trending_ratelimit[visitor] = (now, 1)
    else:
        trending_ratelimit[visitor] = (now, 1)

    return [
        {
            **route.model_dump(exclude=ROUTE_UNSENT),
            "global_rating": round(score, 2),
        }
        for route, score, _ in _top_rated(limit, session)
    ]


@router.get("/personal-leaderboard")
def get_personal_leaderboard(
    # Higher than elsewhere: the app asks for all of a person's own ranked hikes
    limit: int = Query(20, ge=1, le=1000),
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user),
):
    """
    Get the user's personal ranking of trails.
    Scores are normalized 1-10 but only 'shown' if 5+ hikes are ranked.
    """
    # Get all unmatched activities for this user (The Staging Area)
    unmatched_stmt = (
        select(Activity)
        .where(
            Activity.user_id == current_user.id,
            Activity.canonical_route_id.is_(None),
            Activity.is_ignored.is_(False),
        )
        .order_by(Activity.start_date.desc().nulls_last(), Activity.id)
    )
    unmatched_activities = session.exec(unmatched_stmt).all()
    proposals = {
        p.activity_id: proposal_fields(p)
        for p in session.exec(
            select(RouteProposal).where(
                RouteProposal.activity_id.in_([a.id for a in unmatched_activities])
            )
        ).all()
    }
    unmatched = [
        {
            **activity_fields(activity),
            "suggestion": describe_suggestion(activity, session),
            "proposal": proposals.get(activity.id),
        }
        for activity in unmatched_activities
    ]

    # Get matched trail IDs
    matched_routes_stmt = (
        select(Activity.canonical_route_id)
        .where(
            Activity.user_id == current_user.id,
            Activity.canonical_route_id.is_not(None),
            Activity.is_ignored.is_(False),
        )
        .distinct()
    )
    matched_route_ids = session.exec(matched_routes_stmt).all()

    # Handle case where no matched routes exist (but may have unmatched ones)
    if not matched_route_ids:
        return {
            "routes": [],
            "unmatched_activities": unmatched,
            "show_scores": False,
            "hikes_until_scores": hikes_until_scores(current_user, session),
        }

    # Check for calibration status
    remaining = hikes_until_scores(current_user, session)
    show_scores = remaining == 0

    # All of this user's trails, best first
    statement = (
        select(CanonicalRoute, UserRouteRating)
        .outerjoin(
            UserRouteRating,
            (UserRouteRating.canonical_route_id == CanonicalRoute.id)
            & (UserRouteRating.user_id == current_user.id)
            & is_live(),
        )
        .where(CanonicalRoute.id.in_(matched_route_ids))
        .order_by(
            func.coalesce(UserRouteRating.rating_score, 0).desc(),
            CanonicalRoute.name,
            CanonicalRoute.id,
        )
    )
    all_results = session.exec(statement).all()

    # Filter for items that actually have a score
    ranked_results = [r for r in all_results if r[1] is not None]
    unranked_results = [r for r in all_results if r[1] is None]

    # The latest hike on each of those trails, for when and how far
    latest = {
        activity.canonical_route_id: activity
        for activity in session.exec(
            select(Activity)
            .where(
                Activity.user_id == current_user.id,
                Activity.canonical_route_id.in_(matched_route_ids),
                Activity.is_ignored.is_(False),
            )
            .distinct(Activity.canonical_route_id)
            .order_by(
                Activity.canonical_route_id,
                Activity.start_date.desc().nulls_last(),
                Activity.id,
            )
        ).all()
    }

    processed_routes = []

    # Process Ranked Trails
    for route, rating in ranked_results:
        score = rating.rating_score
        latest_activity = latest[route.id]
        hiked = hiked_on_trail(latest_activity)

        processed_routes.append(
            {
                **route.model_dump(exclude=ROUTE_UNSENT),
                "personal_score": round(score, 2) if show_scores else None,
                "is_ranked": True,
                "bucket": assign_bucket_label(score) if show_scores else None,
                "distance_meters": hiked["distance"],
                "moving_time": hiked["moving_time"],
                "elapsed_time": hiked["elapsed_time"],
                "start_date": start_of(latest_activity),
                "notes": latest_activity.notes,
                "public_comment": rating.public_comment,
                "is_private": rating.is_private,
            }
        )

    # Process Unranked Trails
    for route, _ in unranked_results:
        latest_activity = latest[route.id]
        hiked = hiked_on_trail(latest_activity)

        processed_routes.append(
            {
                **route.model_dump(exclude=ROUTE_UNSENT),
                "personal_score": None,
                "is_ranked": False,
                "bucket": None,
                "distance_meters": hiked["distance"],
                "moving_time": hiked["moving_time"],
                "elapsed_time": hiked["elapsed_time"],
                "start_date": start_of(latest_activity),
                "notes": latest_activity.notes,
            }
        )

    # Each trail shows the photos from all their hikes of it
    photos = photos_by_trail(
        {
            (current_user.id, route_id): current_user.display_name
            for route_id in matched_route_ids
        },
        session,
    )
    for processed in processed_routes:
        processed["photos"] = photos.get((current_user.id, processed["id"]), [])

    # `limit` applies to ranked hikes only; unranked hikes are always returned
    # so they can still be ranked (ranked first, then unranked).
    ranked_out = [r for r in processed_routes if r["is_ranked"]][:limit]
    unranked_out = [r for r in processed_routes if not r["is_ranked"]]

    return {
        "routes": ranked_out + unranked_out,
        "unmatched_activities": unmatched,
        "show_scores": show_scores,
        "hikes_until_scores": remaining,
    }


def _card(route: CanonicalRoute, session: Session) -> dict:
    """A trail as one side of a comparison, with what its length needs to be read."""
    parent = session.get(CanonicalRoute, route.parent_id) if route.parent_id else None
    return {
        **route.model_dump(exclude=ROUTE_UNSENT),
        "length_m": trail_length(route),
        **line_facts(route),
        "parent": {"id": parent.id, "name": parent.name} if parent else None,
    }


@router.get("/next-pair")
def get_next_pair(
    fixed_route_id: Optional[int] = Query(None),
    exclude_route_ids: List[int] = Query([]),
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user),
):
    """
    Suggests the next two trails for a user to compare.
    - Always compares pinned hike (A) against ALREADY RANKED hikes (B).
    - Returns status 'FIRST' if no ranked hikes exist yet.
    - `exclude_route_ids` are opponents the user skipped, so they aren't suggested again.
    """
    # Get the pinned route
    if not fixed_route_id:
        # If no fixed ID, pick a random unranked hike as Hike A
        unranked_stmt = (
            select(Activity.canonical_route_id)
            .outerjoin(
                UserRouteRating,
                (UserRouteRating.canonical_route_id == Activity.canonical_route_id)
                & (UserRouteRating.user_id == current_user.id)
                & is_live(),
            )
            .where(
                Activity.user_id == current_user.id,
                Activity.canonical_route_id.is_not(None),
                Activity.is_ignored.is_(False),
                UserRouteRating.rating_score.is_(None),
            )
            .distinct()
        )
        unranked_ids = session.exec(unranked_stmt).all()
        if not unranked_ids:
            raise HTTPException(status_code=404, detail="All hikes are already ranked.")
        fixed_route_id = random.choice(unranked_ids)

    route_a = session.get(CanonicalRoute, fixed_route_id)
    if not route_a:
        raise HTTPException(status_code=404, detail="Pinned route not found.")

    # Get already ranked routes for Hike B (including their Mu/Sigma)
    ranked_stmt = (
        select(CanonicalRoute, UserRouteRating)
        .join(UserRouteRating)
        .where(
            UserRouteRating.user_id == current_user.id,
            CanonicalRoute.id != fixed_route_id,
            is_live(),
        )
    )
    ranked_results = session.exec(ranked_stmt).all()

    # Get latest activity notes for route_a to show to user
    act_stmt = (
        select(Activity)
        .where(
            Activity.user_id == current_user.id,
            Activity.canonical_route_id == route_a.id,
            Activity.is_ignored.is_(False),
        )
        .order_by(Activity.start_date.desc().nulls_last(), Activity.id)
        .limit(1)
    )
    latest_act = session.exec(act_stmt).first()

    if not ranked_results:
        return {
            "status": "FIRST_HIKE",
            "route_a": {
                **_card(route_a, session),
                "strava_notes": latest_act.notes if latest_act else None,
            },
        }

    # Count how many comparisons this specific hike has already had
    comp_count_stmt = select(func.count(Comparison.id)).where(
        Comparison.user_id == current_user.id,
        or_(
            Comparison.winner_route_id == fixed_route_id,
            Comparison.loser_route_id == fixed_route_id,
        ),
    )
    current_comps = session.exec(comp_count_stmt).one()

    # Calculate slow-growing limit: starts at 2, increases very slowly
    total_ranked = len(ranked_results)  # Candidates for Hike B
    max_comps = 2 + int(math.log(total_ranked / 5 + 1))

    if current_comps >= max_comps:
        raise HTTPException(
            status_code=404,
            detail=f"Hike has reached comparison limit ({current_comps}/{max_comps}).",
        )

    # Get rating for Hike A to use as base for match quality
    rating_a = session.get(UserRouteRating, (current_user.id, fixed_route_id))
    if not rating_a:
        # If not initialized yet, we can't do match quality, just return first available
        # But in the new flow, it should be initialized.
        rating_a_mu, rating_a_sigma = 5.0, 1.5
    else:
        rating_a_mu, rating_a_sigma = rating_a.rating_mu, rating_a.rating_sigma
        placing = rating_a.placing_activity_id
        review = placing and session.get(HikeReview, placing)
        if review:
            rating_a_mu = value_of(review)

    # Only hikes whose order isn't settled by the choices made so far
    choices = Choices(current_user, session, {route_a.id: rating_a_mu})
    low, high = choices.limits(route_a.id)
    candidates = []
    for b_route, b_rating in ranked_results:
        is_settled = (
            (route_a.id, b_route.id) in choices.pairs
            or (b_route.id, route_a.id) in choices.pairs
            or not low <= b_rating.rating_mu <= high
        )
        if not is_settled and b_route.id not in exclude_route_ids:
            quality = calculate_match_quality(
                rating_a_mu, rating_a_sigma, b_rating.rating_mu, b_rating.rating_sigma
            )
            candidates.append((quality, b_route))

    if not candidates:
        raise HTTPException(
            status_code=404,
            detail="Pinned hike has been compared against all ranked trails.",
        )

    # Sort by match quality (descending) and pick the best one
    candidates.sort(key=lambda x: x[0], reverse=True)
    best_match_quality, best_b = candidates[0]
    closed = closed_routes([route_a, best_b], session)

    return {
        "status": "COMPARE",
        "route_a": {
            **_card(route_a, session),
            "is_closed": route_a.id in closed,
            "strava_notes": latest_act.notes if latest_act else None,
        },
        "route_b": {**_card(best_b, session), "is_closed": best_b.id in closed},
        "match_quality": round(best_match_quality, 3),
    }


@router.post("/initialize-with-bucket")
def initialize_with_bucket(
    route_id: int,
    bucket: int = Query(..., ge=1, le=3),  # 1, 2, or 3
    # Old clients send it here; new ones send a Review as the body
    public_comment: Annotated[
        Optional[str], Query(max_length=MAX_REVIEW_LENGTH)
    ] = None,
    review: Annotated[Optional[Review], Body()] = None,
    update: bool = False,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user),
    # The hike reviewed. Left out, it is the one last reviewed, else the latest
    activity_id: Optional[uuid.UUID] = None,
):
    """
    Reviews a hike with the selected bucket, and works out the trail's score from the
    reviews of all hikes on it. A hike already reviewed only changes with `update`.
    Reviewing starts the choices about the trail over.
    """
    if not session.get(CanonicalRoute, route_id):
        raise HTTPException(status_code=404, detail="Route not found")

    if review and review.public_comment is not None:
        public_comment = review.public_comment
    # Blank or whitespace-only comments are stored as None
    if public_comment is not None:
        public_comment = public_comment.strip() or None
    if is_refused(public_comment):
        raise HTTPException(status_code=400, detail=REFUSAL)

    lock_user(current_user, session)
    logged = session.exec(
        select(Activity)
        .where(
            Activity.user_id == current_user.id,
            Activity.canonical_route_id == route_id,
            Activity.is_ignored.is_(False),
        )
        .order_by(Activity.start_date.desc().nulls_last(), Activity.id)
    ).all()
    if not logged:
        raise HTTPException(status_code=400, detail="Log this hike before ranking it.")

    rating = session.get(UserRouteRating, (current_user.id, route_id))
    reviews = reviews_of(current_user.id, route_id, session)
    if activity_id:
        activity = next((a for a in logged if a.id == activity_id), None)
        if not activity:
            raise HTTPException(status_code=404, detail="Hike not found.")
        written = session.get(HikeReview, activity.id)
        is_repeat = bool(rating and written)
    else:
        written, activity = reviews[0] if reviews else (None, logged[0])
        is_repeat = bool(rating) and not is_lapsed(current_user.id, route_id, session)

    if is_repeat and not update:
        # A retry after a lost answer may carry a reworded review
        if public_comment and written and public_comment != written.public_comment:
            written.public_comment = public_comment
            written.reviewed_at = rating.last_ranked_at = datetime.utcnow()
            settle(current_user.id, {route_id: average(reviews)}, session)
        elif public_comment and not written:
            rating.public_comment = public_comment
            rating.last_ranked_at = datetime.utcnow()
        if review and review.is_private is not None:
            rating.is_private = review.is_private
        session.commit()
        if review and review.is_private is False:
            offer_cover(route_id, session)
        return {"status": "already_ranked"}

    # Map buckets to starting scores
    # 1: A Hill (0-3.9), 2: Another Hike (4-6.9), 3: Peak (7-10)
    score = {1: 2.0, 2: 5.5, 3: 8.5}[bucket]

    before = {route_id: average(reviews)}
    if rating and is_lapsed(current_user.id, route_id, session):
        # Its reviews are hidden, so this one starts the score afresh
        rating.rating_score = rating.rating_mu = score
    if not rating:
        rating = UserRouteRating(
            user_id=current_user.id,
            canonical_route_id=route_id,
            is_private=current_user.is_private,
            rating_score=score,
            rating_mu=score,
        )
    else:
        forget_choices(current_user.id, route_id, session)
    if review and review.is_private is not None:
        rating.is_private = review.is_private
    rating.rating_sigma = 1.0
    # When the hiker last said what they think: orders the feed
    rating.last_ranked_at = datetime.utcnow()
    # The choices asked next are about this hike
    session.exec(
        change_rows(UserRouteRating)
        .where(UserRouteRating.user_id == current_user.id)
        .values(placing_activity_id=None)
    )
    rating.placing_activity_id = activity.id
    session.add(rating)
    # A score from before there were reviews of hikes is kept at the same level
    is_older = not reviews and assign_bucket_label(
        rating.rating_score
    ) == assign_bucket_label(score)
    write_review(
        activity,
        score,
        public_comment,
        session,
        start=rating.rating_score if is_older else None,
    )
    settle(current_user.id, before, session)
    session.commit()
    if not rating.is_private:
        offer_cover(route_id, session)

    return {"status": "success"}


@router.put("/comment/{route_id}")
def change_comment(
    route_id: int,
    review: Review,
    # The hike whose review to change. Left out, it is the one last reviewed
    activity_id: Optional[uuid.UUID] = None,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user),
):
    """
    Change the comment on one review, or who sees the trail's reviews, and keep the
    score. What isn't sent stays as it is, and an empty comment removes the one there.
    """
    lock_user(current_user, session)
    rating = session.get(UserRouteRating, (current_user.id, route_id))
    if not rating:
        raise HTTPException(status_code=404, detail="Rank this hike first.")
    reviews = reviews_of(current_user.id, route_id, session)
    written = next(
        (r for r, a in reviews if activity_id in (None, a.id)),
        None,
    )
    if activity_id and not written:
        raise HTTPException(status_code=404, detail="Review not found.")
    if review.public_comment is not None:
        comment = review.public_comment.strip() or None
        if is_refused(comment):
            raise HTTPException(status_code=400, detail=REFUSAL)
        target = written or rating
        if comment != target.public_comment:
            target.public_comment = comment
            rating.last_ranked_at = datetime.utcnow()
            if written:
                # Its date stays, so that older reviews don't pass newer ones
                settle(current_user.id, {route_id: average(reviews)}, session)
    if review.is_private is not None:
        rating.is_private = review.is_private
    session.commit()
    if review.is_private is False:
        offer_cover(route_id, session)
    return {"status": "success"}


@router.delete("/review/{activity_id}")
def delete_one_review(
    activity_id: uuid.UUID,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user),
):
    """
    Deletes the review of one hike. The hike stays, and so do the other reviews of the
    trail, which the score now comes from. Deleting twice is fine.
    """
    lock_user(current_user, session)
    activity = session.get(Activity, activity_id)
    if activity and activity.user_id == current_user.id:
        delete_review(current_user, activity, session)
    session.commit()
    return {"status": "success"}


@router.delete("/route/{route_id}")
def delete_ranking(
    route_id: int,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user),
):
    """
    Deletes the score and review of a trail and the choices about it. The hikes stay,
    as not ranked yet. Deleting twice is fine.
    """
    lock_user(current_user, session)
    delete_rating(current_user, route_id, session)
    session.commit()
    return {"status": "success"}


@router.post("/vote")
def post_vote(
    winner_id: int,
    loser_id: int,
    # The trail just reviewed. Older apps don't send it
    pinned_id: Optional[int] = None,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user),
):
    """
    Records a comparison and updates both scores with TrueSkill, so that this choice
    and earlier ones hold.
    """
    if winner_id == loser_id:
        raise HTTPException(
            status_code=400, detail="A hike cannot be compared against itself."
        )

    lock_user(current_user, session)
    # Fetch the ratings for both routes before recording anything
    winner_rating = session.get(UserRouteRating, (current_user.id, winner_id))
    loser_rating = session.get(UserRouteRating, (current_user.id, loser_id))

    if not winner_rating or not loser_rating:
        raise HTTPException(
            status_code=400,
            detail="One of the routes is not yet initialized for this user.",
        )

    # A pair is only offered once, so the same answer again is a repeated request
    repeated = session.exec(
        select(Comparison.id).where(
            Comparison.user_id == current_user.id,
            Comparison.winner_route_id == winner_id,
            Comparison.loser_route_id == loser_id,
        )
    ).first()
    if repeated:
        return _vote_result(current_user, winner_rating, loser_rating, session)

    vote(current_user, winner_id, loser_id, pinned_id, session)
    # The hiker changed their answer
    opposite = session.exec(
        select(Comparison).where(
            Comparison.user_id == current_user.id,
            Comparison.winner_route_id == loser_id,
            Comparison.loser_route_id == winner_id,
        )
    ).all()
    for comparison in opposite:
        session.delete(comparison)
    session.add(
        Comparison(
            user_id=current_user.id, winner_route_id=winner_id, loser_route_id=loser_id
        )
    )
    session.commit()

    return _vote_result(current_user, winner_rating, loser_rating, session)


def _vote_result(
    user: User, winner: UserRouteRating, loser: UserRouteRating, session: Session
) -> dict:
    if not can_see_scores(user, session):
        return {"status": "success"}
    return {
        "status": "success",
        "winner_score": round(winner.rating_score, 2),
        "loser_score": round(loser.rating_score, 2),
        "winner_sigma": round(winner.rating_sigma, 3),
    }


@router.get("/friends-leaderboard")
def get_friends_leaderboard(
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user),
):
    """
    Get a leaderboard showing trails ranked by your friends.
    """
    # Get friends
    friends_stmt = select(Follow.followed_id).where(
        Follow.follower_id == current_user.id, Follow.status == "accepted"
    )
    friend_ids = session.exec(friends_stmt).all()

    if not friend_ids:
        return []

    # Get average scores from friends
    stmt = (
        select(
            CanonicalRoute,
            func.avg(UserRouteRating.rating_score).label("avg_score"),
            func.count(UserRouteRating.user_id).label("friend_count"),
        )
        .join(UserRouteRating, UserRouteRating.canonical_route_id == CanonicalRoute.id)
        .where(
            UserRouteRating.user_id.in_(friend_ids),
            is_live(),
            visible_to(current_user.id),
        )
        .group_by(CanonicalRoute.id)
        .order_by(text("avg_score DESC"))
    )
    results = session.exec(stmt).all()
    return [
        {
            **route.model_dump(exclude=ROUTE_UNSENT),
            "friends_avg_score": round(avg_score, 2),
            "friends_count": friend_count,
        }
        for route, avg_score, friend_count in results
    ]


@router.get("/route/{route_id}")
def get_route_detail(
    route_id: int,
    session: Session = Depends(get_session),
    current_user: Optional[User] = Depends(get_current_user),
):
    """
    Returns detailed info about a specific route, including:
    - Metadata (desc, image)
    - User's personal rating
    - Friends' average rating
    - Global average rating
    - Reviews/Comparisons from friends or global
    """
    route = session.get(CanonicalRoute, route_id)
    if not route:
        raise HTTPException(status_code=404, detail="Route not found")

    # Calibration Check: Does current user see scores?
    remaining = hikes_until_scores(current_user, session)
    show_scores = remaining == 0

    # Personal Rating
    personal = session.exec(
        select(UserRouteRating).where(
            UserRouteRating.user_id == current_user.id,
            UserRouteRating.canonical_route_id == route_id,
            is_live(),
        )
    ).first()

    hiked = (
        Activity.user_id == current_user.id,
        Activity.canonical_route_id == route_id,
        Activity.is_ignored.is_(False),
    )
    times_hiked = session.exec(select(func.count(Activity.id)).where(*hiked)).one()
    last_hike = session.exec(
        select(Activity)
        .where(*hiked, Activity.start_date.is_not(None))
        .order_by(Activity.start_date.desc().nulls_last(), Activity.id)
        .limit(1)
    ).first()

    # Friend Circle Rating
    friend_ids = []
    if current_user:
        friend_ids_stmt = select(Follow.followed_id).where(
            Follow.follower_id == current_user.id, Follow.status == "accepted"
        )
        friend_ids = session.exec(friend_ids_stmt).all()

    circle_avg = None
    circle_count = 0
    if friend_ids:
        circle_stmt = select(
            func.avg(UserRouteRating.rating_score),
            func.count(UserRouteRating.user_id),
        ).where(
            UserRouteRating.canonical_route_id == route_id,
            UserRouteRating.user_id.in_(friend_ids),
            is_live(),
            visible_to(current_user.id),
        )
        circle_avg, circle_count = session.exec(circle_stmt).one()

    # Whose reviews show under "friends"
    relevant_user_ids = [current_user.id] + list(friend_ids)

    # One entry for each review. A ranking from a hike that has since moved away has
    # none, and shows the text it has
    shown_reviews = (
        select(
            HikeReview.activity_id,
            HikeReview.score,
            HikeReview.public_comment,
            HikeReview.reviewed_at,
            Activity.user_id,
        )
        .join(Activity, Activity.id == HikeReview.activity_id)
        .where(Activity.canonical_route_id == route_id, Activity.is_ignored.is_(False))
        .subquery()
    )
    text_of = func.coalesce(
        shown_reviews.c.public_comment,
        case(
            (shown_reviews.c.activity_id.is_(None), UserRouteRating.public_comment),
        ),
    )
    written_at = func.coalesce(
        shown_reviews.c.reviewed_at, UserRouteRating.last_ranked_at
    )

    def latest_reviews(*who) -> list:
        return session.exec(
            select(
                UserRouteRating,
                User.display_name,
                shown_reviews.c.activity_id,
                text_of,
                written_at,
            )
            .join(User, User.id == UserRouteRating.user_id)
            .outerjoin(
                shown_reviews, shown_reviews.c.user_id == UserRouteRating.user_id
            )
            .where(
                UserRouteRating.canonical_route_id == route_id,
                is_live(),
                # Something to show: words, or photos on a review without any
                or_(
                    func.btrim(text_of, " \t\r\n") != "",
                    select(ReviewPhoto.id)
                    .where(ReviewPhoto.activity_id == shown_reviews.c.activity_id)
                    .exists(),
                ),
                *who,
            )
            .order_by(written_at.desc(), shown_reviews.c.activity_id)
            .limit(10)
        ).all()

    friend_rows = latest_reviews(
        UserRouteRating.user_id.in_(relevant_user_ids), visible_to(current_user.id)
    )
    global_rows = latest_reviews(
        UserRouteRating.is_private.is_(False),
        UserRouteRating.user_id.not_in(blocked_with(current_user.id)),
    )

    maps = maps_of(
        [row[2] for row in friend_rows + global_rows if row[2]],
        current_user.id,
        session,
    )
    # A review without a hike of its own opens the hiker's latest
    latest = reviewed_hikes(
        route_id,
        {row[0].user_id for row in friend_rows + global_rows if not row[2]},
        current_user.id,
        session,
    )

    # Every hike of the viewer's own, reviewed or not, so that each can be found
    my_activities = session.exec(
        select(Activity)
        .where(*hiked)
        .order_by(Activity.start_date.desc().nulls_last(), Activity.id)
    ).all()

    # Only a review of a hike of its own has photos, but a hike can have them without
    photos = photos_by_hike(
        {row[2]: row[1] for row in friend_rows + global_rows if row[2]}
        | {activity.id: current_user.display_name for activity in my_activities},
        session,
    )

    def entry(rating, name, activity_id, comment, date) -> dict:
        shown_photos = photos.get(activity_id, [])
        score = rating.rating_score
        if not activity_id:
            activity_id, has_map = latest.get(rating.user_id, (None, False))
        else:
            has_map = maps.get(activity_id, False)
        return {
            "user": name,
            "user_id": rating.user_id,
            "text": (comment or "").strip(),
            "date": as_utc(date),
            "is_private": rating.is_private,
            "rating": round(score, 2)
            if show_scores or rating.user_id != current_user.id
            else None,
            "activity_id": activity_id,
            "has_map": has_map,
            "photos": shown_photos,
        }

    friends_list = [entry(*row) for row in friend_rows]
    global_list = [entry(*row) for row in global_rows]

    # All of the viewer's own reviews, with or without text, to change one by one
    my_reviews = [
        {
            "activity_id": activity.id,
            "hiked_on": start_of(activity),
            "reviewed_at": as_utc(review.reviewed_at),
            "text": review.public_comment,
            "rating": round(personal.rating_score, 2) if show_scores else None,
            "photos": photos.get(activity.id, []),
        }
        for review, activity in (
            reviews_of(current_user.id, route_id, session) if personal else []
        )
    ]

    reviewed = {entry["activity_id"]: entry for entry in my_reviews}
    my_hikes = []
    for activity in my_activities:
        walked = hiked_on_trail(activity)
        my_hikes.append(
            {
                "activity_id": activity.id,
                "hiked_on": start_of(activity),
                "distance_meters": walked["distance"],
                "moving_time": walked["moving_time"],
                "source": activity.source,
                "photos": photos.get(activity.id, []),
                "review": reviewed.get(activity.id),
            }
        )

    global_avg, _ = public_ratings([route_id], session).get(route_id, (None, 0))

    parent = session.get(CanonicalRoute, route.parent_id) if route.parent_id else None
    section_count = session.exec(
        select(func.count(CanonicalRoute.id)).where(
            CanonicalRoute.parent_id == route_id
        )
    ).one()

    heights, heights_at = elevation_profile(route, parent, session) or (None, None)

    return {
        **route.model_dump(exclude=ROUTE_UNSENT),
        "length_m": trail_length(route),
        **line_facts(route),
        "parent": {"id": parent.id, "name": parent.name} if parent else None,
        "section_count": section_count,
        "is_bookmarked": session.get(Bookmark, (current_user.id, route_id)) is not None,
        "notices": notices_for(route, session),
        "elevation": elevation_of(route, parent, session),
        "elevation_profile": heights,
        "elevation_at": heights_at,
        "personal_rating": round(personal.rating_score, 2)
        if personal and show_scores
        else None,
        "is_ranked": personal is not None,
        "times_hiked": times_hiked,
        "last_hiked": start_of(last_hike) if last_hike else None,
        "circle_avg": round(circle_avg, 2) if circle_avg is not None else None,
        "circle_count": circle_count,
        "global_rating": round(global_avg, 2) if global_avg is not None else None,
        "reviews": {"friends": friends_list, "global": global_list},
        "my_reviews": my_reviews,
        "my_hikes": my_hikes,
        "hiker_photos": public_photos(route_id, current_user.id, session),
        "show_scores": show_scores,
        "hikes_until_scores": remaining,
    }
