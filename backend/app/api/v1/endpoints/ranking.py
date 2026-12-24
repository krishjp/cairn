from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlmodel import Session, select, func, text, or_
from typing import List, Optional
from app.core.db import get_session
from app.models.models import (
    CanonicalRoute,
    Activity,
    User,
    UserRouteRating,
    Follow,
    Comparison,
)
import random
import math
from datetime import datetime
from app.api.deps import get_current_user
from app.services.ranking_service import (
    update_rating,
    calculate_match_quality,
    assign_bucket_label,
    can_see_scores,
)
from app.services.matching import describe_suggestion
from app.services.sections import trail_length

router = APIRouter()


@router.get("/leaderboard")
def get_leaderboard(limit: int = 20, session: Session = Depends(get_session)):
    """
    Get the global leaderboard of trails.
    Calculates average scores across ALL users.
    """
    stmt = (
        select(
            CanonicalRoute,
            func.avg(UserRouteRating.rating_score).label("avg_score"),
            func.count(UserRouteRating.user_id).label("total_ratings")
        )
        .join(UserRouteRating, UserRouteRating.canonical_route_id == CanonicalRoute.id)
        .group_by(CanonicalRoute.id)
        .order_by(text("avg_score DESC"))
        .limit(limit)
    )
    results = session.exec(stmt).all()
    
    return [
        {
            **route.model_dump(exclude={"geometry"}),
            "global_rating": round(avg_score, 2),
            "total_ratings": total_ratings
        }
        for route, avg_score, total_ratings in results
    ]


# Simple in-memory ratelimit for public endpoints
trending_ratelimit = {}

@router.get("/trending")
def get_trending_routes(request: Request, limit: int = 3, session: Session = Depends(get_session)):
    """
    Get trending trails for the public landing page.
    Ratelimited by IP.
    """
    client_ip = request.client.host
    now = datetime.utcnow()
    
    # 30 requests per minute
    if client_ip in trending_ratelimit:
        last_req, count = trending_ratelimit[client_ip]
        if (now - last_req).total_seconds() < 60:
            if count >= 30:
                raise HTTPException(status_code=429, detail="Too many requests")
            trending_ratelimit[client_ip] = (last_req, count + 1)
        else:
            trending_ratelimit[client_ip] = (now, 1)
    else:
        trending_ratelimit[client_ip] = (now, 1)

    stmt = (
        select(
            CanonicalRoute,
            func.avg(UserRouteRating.rating_score).label("avg_score")
        )
        .join(UserRouteRating, UserRouteRating.canonical_route_id == CanonicalRoute.id)
        .group_by(CanonicalRoute.id)
        .order_by(text("avg_score DESC"))
        .limit(limit)
    )
    results = session.exec(stmt).all()
    
    return [
        {
            **route.model_dump(exclude={"geometry"}),
            "global_rating": round(avg_score, 2)
        }
        for route, avg_score in results
    ]




@router.get("/personal-leaderboard")
def get_personal_leaderboard(
    limit: int = 20,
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
        .order_by(Activity.start_date.desc())
    )
    unmatched = [
        {
            **activity.model_dump(exclude={"raw_polyline"}),
            "suggestion": describe_suggestion(activity, session),
        }
        for activity in session.exec(unmatched_stmt).all()
    ]

    # Get matched trail IDs
    matched_routes_stmt = (
        select(Activity.canonical_route_id)
        .where(
            Activity.user_id == current_user.id,
            Activity.canonical_route_id.is_not(None),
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
        }

    # Check for calibration status
    show_scores = can_see_scores(current_user, session)

    # Fetch ALL ranked trails for this user to calculate accurate percentiles
    statement = (
        select(CanonicalRoute, UserRouteRating.rating_score)
        .outerjoin(
            UserRouteRating,
            (UserRouteRating.canonical_route_id == CanonicalRoute.id)
            & (UserRouteRating.user_id == current_user.id),
        )
        .where(CanonicalRoute.id.in_(matched_route_ids))
        .order_by(func.coalesce(UserRouteRating.rating_score, 0).desc())
    )
    all_results = session.exec(statement).all()

    # Filter for items that actually have a score
    ranked_results = [r for r in all_results if r[1] is not None]
    unranked_results = [r for r in all_results if r[1] is None]

    total_ranked = len(ranked_results)

    processed_routes = []

    # Process Ranked Trails
    for i, (route, score) in enumerate(ranked_results):
        bucket = assign_bucket_label(i, total_ranked)

        # Find the most recent activity for this route to get metrics
        activity_stmt = (
            select(Activity)
            .where(
                Activity.user_id == current_user.id,
                Activity.canonical_route_id == route.id,
            )
            .order_by(Activity.start_date.desc())
            .limit(1)
        )
        latest_activity = session.exec(activity_stmt).first()

        processed_routes.append(
            {
                **route.model_dump(exclude={"geometry"}),
                "personal_score": round(score, 2),
                "is_ranked": True,
                "bucket": bucket,
                "distance_meters": latest_activity.distance if latest_activity else 0,
                "moving_time": latest_activity.moving_time if latest_activity else 0,
                "start_date": latest_activity.start_date if latest_activity else None,
                "notes": latest_activity.notes if latest_activity else None,
                "public_comment": session.get(
                    UserRouteRating, (current_user.id, route.id)
                ).public_comment,
            }
        )

    # Process Unranked Trails
    for route, _ in unranked_results:
        activity_stmt = (
            select(Activity)
            .where(
                Activity.user_id == current_user.id,
                Activity.canonical_route_id == route.id,
            )
            .order_by(Activity.start_date.desc())
            .limit(1)
        )
        latest_activity = session.exec(activity_stmt).first()

        processed_routes.append(
            {
                **route.model_dump(exclude={"geometry"}),
                "personal_score": 0,
                "is_ranked": False,
                "bucket": None,
                "distance_meters": latest_activity.distance if latest_activity else 0,
                "moving_time": latest_activity.moving_time if latest_activity else 0,
                "start_date": latest_activity.start_date if latest_activity else None,
                "notes": latest_activity.notes if latest_activity else None,
            }
        )

    # `limit` applies to ranked hikes only; unranked hikes are always returned
    # so they can still be ranked (ranked first, then unranked).
    ranked_out = [r for r in processed_routes if r["is_ranked"]][:limit]
    unranked_out = [r for r in processed_routes if not r["is_ranked"]]

    return {
        "routes": ranked_out + unranked_out,
        "unmatched_activities": unmatched,
        "show_scores": show_scores,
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
                & (UserRouteRating.user_id == current_user.id),
            )
            .where(
                Activity.user_id == current_user.id,
                Activity.canonical_route_id.is_not(None),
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
        )
    )
    ranked_results = session.exec(ranked_stmt).all()

    # Get latest activity notes for route_a to show to user
    act_stmt = (
        select(Activity)
        .where(
            Activity.user_id == current_user.id,
            Activity.canonical_route_id == route_a.id,
        )
        .order_by(Activity.start_date.desc())
        .limit(1)
    )
    latest_act = session.exec(act_stmt).first()

    if not ranked_results:
        return {
            "status": "FIRST_HIKE",
            "route_a": {
                **route_a.model_dump(exclude={"geometry"}),
                "strava_notes": latest_act.notes if latest_act else None,
            },
        }

    # Count how many comparisons this specific hike has already had
    comp_count_stmt = select(func.count(Comparison.id)).where(
        Comparison.user_id == current_user.id,
        or_(
            Comparison.winner_route_id == fixed_route_id,
            Comparison.loser_route_id == fixed_route_id
        )
    )
    current_comps = session.exec(comp_count_stmt).one()

    # Calculate slow-growing limit: starts at 2, increases very slowly
    total_ranked = len(ranked_results) # Candidates for Hike B
    max_comps = 2 + int(math.log(total_ranked / 5 + 1))
    
    if current_comps >= max_comps:
        raise HTTPException(
            status_code=404,
            detail=f"Hike has reached comparison limit ({current_comps}/{max_comps})."
        )


    # Get rating for Hike A to use as base for match quality
    rating_a = session.get(UserRouteRating, (current_user.id, fixed_route_id))
    if not rating_a:
        # If not initialized yet, we can't do match quality, just return first available
        # But in the new flow, it should be initialized.
        rating_a_mu, rating_a_sigma = 5.0, 1.5
    else:
        rating_a_mu, rating_a_sigma = rating_a.rating_mu, rating_a.rating_sigma

    # Filter for uncompared pairs and calculate quality
    existing_comps = session.exec(
        select(Comparison).where(Comparison.user_id == current_user.id)
    ).all()
    seen_pairs = set()
    for comp in existing_comps:
        seen_pairs.add(tuple(sorted((comp.winner_route_id, comp.loser_route_id))))

    candidates = []
    for b_route, b_rating in ranked_results:
        pair = tuple(sorted((route_a.id, b_route.id)))
        if pair not in seen_pairs and b_route.id not in exclude_route_ids:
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

    return {
        "status": "COMPARE",
        "route_a": {
            **route_a.model_dump(exclude={"geometry"}),
            "strava_notes": latest_act.notes if latest_act else None,
        },
        "route_b": best_b.model_dump(exclude={"geometry"}),
        "match_quality": round(best_match_quality, 3),
    }


def sync_global_route_rating(route_id: int, session: Session):
    """Calculates and persists the global average for a route to the CanonicalRoute table."""
    avg_stmt = select(func.avg(UserRouteRating.rating_score)).where(
        UserRouteRating.canonical_route_id == route_id
    )
    avg_score = session.exec(avg_stmt).one()
    if avg_score is not None:
        route = session.get(CanonicalRoute, route_id)
        if route:
            route.rating_score = avg_score
            session.add(route)
            session.commit()


@router.post("/initialize-with-bucket")
def initialize_with_bucket(
    route_id: int,
    bucket: int = Query(..., ge=1, le=3),  # 1, 2, or 3
    public_comment: Optional[str] = None,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user),
):
    """Sets the initial score for a hike based on the selected bucket."""
    if not session.get(CanonicalRoute, route_id):
        raise HTTPException(status_code=404, detail="Route not found")

    # Blank or whitespace-only comments are stored as None
    if public_comment is not None:
        public_comment = public_comment.strip() or None

    # Check if already ranked
    existing = session.get(UserRouteRating, (current_user.id, route_id))
    if existing:
        return {"status": "already_ranked"}

    # Map buckets to priors
    # 1: A Hill (0-3.9)   -> mu=2.0, sigma=1.0
    # 2: Another Hike (4-6.9) -> mu=5.5, sigma=1.0
    # 3: Peak (7-10)      -> mu=8.5, sigma=1.0
    priors = {
        1: {"mu": 2.0, "sigma": 1.0, "score": 2.0},
        2: {"mu": 5.5, "sigma": 1.0, "score": 5.5},
        3: {"mu": 8.5, "sigma": 1.0, "score": 8.5},
    }

    prior = priors.get(bucket, {"mu": 5.0, "sigma": 1.5, "score": 5.0})

    # Create baseline rating
    rating = UserRouteRating(
        user_id=current_user.id,
        canonical_route_id=route_id,
        rating_score=prior["score"],
        rating_mu=prior["mu"],
        rating_sigma=prior["sigma"],
        last_ranked_at=datetime.utcnow(),
        public_comment=public_comment,
    )
    session.add(rating)
    session.commit()
    
    # Update Global Average
    sync_global_route_rating(route_id, session)
    
    return {"status": "success", "score": prior["score"]}


@router.post("/vote")
def post_vote(
    winner_id: int,
    loser_id: int,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user),
):
    """
    Records a comparison and updates scores using TrueSkill Bayesian logic.
    """
    if winner_id == loser_id:
        raise HTTPException(
            status_code=400, detail="A hike cannot be compared against itself."
        )

    # Fetch the ratings for both routes before recording anything
    winner_rating = session.get(UserRouteRating, (current_user.id, winner_id))
    loser_rating = session.get(UserRouteRating, (current_user.id, loser_id))

    if not winner_rating or not loser_rating:
        raise HTTPException(
            status_code=400,
            detail="One of the routes is not yet initialized for this user.",
        )

    # Record the comparison for history
    comparison = Comparison(
        user_id=current_user.id, winner_route_id=winner_id, loser_route_id=loser_id
    )
    session.add(comparison)

    # Apply TrueSkill Update
    (new_w_mu, new_w_sigma), (new_l_mu, new_l_sigma) = update_rating(
        winner_rating.rating_mu,
        winner_rating.rating_sigma,
        loser_rating.rating_mu,
        loser_rating.rating_sigma,
    )

    # Update the records
    winner_rating.rating_mu = new_w_mu
    winner_rating.rating_sigma = new_w_sigma
    winner_rating.rating_score = new_w_mu  # Display score is the Mean
    winner_rating.last_ranked_at = datetime.utcnow()

    loser_rating.rating_mu = new_l_mu
    loser_rating.rating_sigma = new_l_sigma
    loser_rating.rating_score = new_l_mu  # Display score is the Mean
    loser_rating.last_ranked_at = datetime.utcnow()

    session.add(winner_rating)
    session.add(loser_rating)
    session.commit()

    # Update Global Averages
    sync_global_route_rating(winner_id, session)
    sync_global_route_rating(loser_id, session)

    return {
        "status": "success",
        "winner_score": round(winner_rating.rating_score, 2),
        "loser_score": round(loser_rating.rating_score, 2),
        "winner_sigma": round(winner_rating.rating_sigma, 3),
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
        .where(UserRouteRating.user_id.in_(friend_ids))
        .group_by(CanonicalRoute.id)
        .order_by(text("avg_score DESC"))
    )
    results = session.exec(stmt).all()

    return [
        {
            **route.model_dump(exclude={"geometry"}),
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
    show_scores = bool(current_user) and can_see_scores(current_user, session)

    # Personal Rating
    personal = None
    if current_user:
        personal = session.get(UserRouteRating, (current_user.id, route_id))

    # Friend Circle Rating
    friend_ids = []
    if current_user:
        friend_ids_stmt = select(Follow.followed_id).where(
            Follow.follower_id == current_user.id, Follow.status == "accepted"
        )
        friend_ids = session.exec(friend_ids_stmt).all()

    circle_avg = 0
    circle_count = 0
    if friend_ids:
        circle_stmt = select(
            func.avg(UserRouteRating.rating_score),
            func.count(UserRouteRating.user_id),
        ).where(
            UserRouteRating.canonical_route_id == route_id,
            UserRouteRating.user_id.in_(friend_ids),
        )
        circle_avg, circle_count = session.exec(circle_stmt).one()

    # Reviews (using notes from Activities)
    relevant_user_ids = (
        [current_user.id] + list(friend_ids) if current_user else list(friend_ids)
    )

    friend_reviews = (
        select(UserRouteRating, User.display_name)
        .join(User, User.id == UserRouteRating.user_id)
        .where(
            UserRouteRating.canonical_route_id == route_id,
            UserRouteRating.user_id.in_(relevant_user_ids),
            UserRouteRating.public_comment.is_not(None),
            func.btrim(UserRouteRating.public_comment, " \t\r\n") != "",
        )
        .order_by(UserRouteRating.last_ranked_at.desc())
        .limit(10)
    )
    friends_list = [
        {
            "user": name,
            "text": rating.public_comment,
            "date": rating.last_ranked_at,
            "rating": round(rating.rating_score, 2) if show_scores else None,
        }
        for rating, name in session.exec(friend_reviews).all()
    ]

    global_reviews_stmt = (
        select(UserRouteRating, User.display_name)
        .join(User, User.id == UserRouteRating.user_id)
        .where(
            UserRouteRating.canonical_route_id == route_id,
            UserRouteRating.public_comment.is_not(None),
            func.btrim(UserRouteRating.public_comment, " \t\r\n") != "",
            or_(
                User.is_private == False,
                User.id.in_(relevant_user_ids)
            )
        )
        .order_by(UserRouteRating.last_ranked_at.desc())
        .limit(10)
    )
    global_list = [
        {
            "user": name,
            "text": rating.public_comment,
            "date": rating.last_ranked_at,
            "rating": round(rating.rating_score, 2) if show_scores else None,
        }
        for rating, name in session.exec(global_reviews_stmt).all()
    ]

    # Global Rating Average
    global_stmt = select(func.avg(UserRouteRating.rating_score)).where(
        UserRouteRating.canonical_route_id == route_id
    )
    global_avg = session.exec(global_stmt).one() or 5.0

    parent = session.get(CanonicalRoute, route.parent_id) if route.parent_id else None
    section_count = session.exec(
        select(func.count(CanonicalRoute.id)).where(CanonicalRoute.parent_id == route_id)
    ).one()

    return {
        **route.model_dump(exclude={"geometry"}),
        "length_m": trail_length(route),
        "parent": {"id": parent.id, "name": parent.name} if parent else None,
        "section_count": section_count,
        "personal_rating": round(personal.rating_score, 2) if personal and show_scores else None,
        "circle_avg": round(circle_avg, 2) if circle_avg and show_scores else None,
        "circle_count": circle_count,
        "global_rating": round(global_avg, 2) if show_scores else None,
        "reviews": {"friends": friends_list, "global": global_list},
        "show_scores": show_scores,
    }



