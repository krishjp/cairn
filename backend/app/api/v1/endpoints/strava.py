from typing import Optional
from urllib.parse import urlencode
from fastapi import APIRouter, Depends, Query, Request, HTTPException
from fastapi.responses import RedirectResponse
from pydantic import BaseModel
from sqlmodel import Session, select
from app.core.db import get_session
from app.core.config import settings
from app.core.redirects import require_allowed_redirect
from app.services import strava as strava_service
from app.services.strava import get_activity_stream, stream_to_wkt
from app.services.matching import match_activity_to_route
from app.services.ranking_service import hikes_until_scores
from app.models.models import (
    User,
    Activity,
    StravaAccount,
    Follow,
    CanonicalRoute,
    UserRouteRating,
    activity_fields,
)
from app.api.deps import get_current_user
import uuid
import logging
from datetime import datetime
from app.core.security import (
    create_access_token,
    create_purpose_token,
    read_purpose_token,
)
from app.services.accounts import own_profile, unique_username

router = APIRouter()
logger = logging.getLogger(__name__)

# Marks the OAuth `state` of someone linking Strava to an account they already have
LINK_PURPOSE = "strava-link"
LINK_EXPIRE_MINUTES = 15


def _authorize_url(state: str) -> str:
    if settings.STRAVA_MOCK:
        # Skip Strava's consent page and go straight to our own callback.
        query = urlencode({"code": "mock", "state": state})
        return f"{settings.STRAVA_REDIRECT_URI}?{query}"
    params = urlencode(
        {
            "client_id": settings.STRAVA_CLIENT_ID,
            "response_type": "code",
            "redirect_uri": settings.STRAVA_REDIRECT_URI,
            "approval_prompt": "auto",
            "scope": "read,activity:read_all",
            "state": state,
        }
    )
    return f"https://www.strava.com/oauth/authorize?{params}"


@router.get("/authorize")
def authorize(redirect_uri: str = "cairn-app://auth/strava"):
    """Start signing in with Strava."""
    require_allowed_redirect(redirect_uri)
    return {"url": _authorize_url(redirect_uri)}


@router.post("/link/start")
def start_link(
    redirect_uri: str = "cairn-app://auth/strava",
    current_user: User = Depends(get_current_user),
):
    """Start connecting Strava to the signed-in account."""
    require_allowed_redirect(redirect_uri)
    state = create_purpose_token(
        LINK_PURPOSE,
        {"uid": str(current_user.id), "redirect_uri": redirect_uri},
        LINK_EXPIRE_MINUTES,
    )
    return {"url": _authorize_url(state)}


class LinkFinish(BaseModel):
    code: str
    state: str


@router.post("/link/finish")
def finish_link(
    link: LinkFinish,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user),
):
    """
    Connect Strava, using what the callback handed to the app.
    Done here and not in the callback, because only this request proves that whoever
    approved access in Strava is also signed in to the account that asked for it.
    """
    claims = read_purpose_token(LINK_PURPOSE, link.state)
    if not claims or claims.get("uid") != str(current_user.id):
        raise HTTPException(
            status_code=400, detail="This Strava request has expired. Please try again."
        )
    try:
        token_data = strava_service.exchange_code_for_token(link.code)
        strava_id = token_data["athlete"]["id"]
    except Exception as e:
        logger.error(f"Strava link error: {e}")
        raise HTTPException(
            status_code=400,
            detail="Strava didn't confirm the connection. Please try again.",
        )

    account = session.get(StravaAccount, strava_id)
    if account and account.user_id != current_user.id:
        raise HTTPException(
            status_code=409,
            detail="That Strava account already belongs to another Cairn account.",
        )
    if not account:
        other = session.exec(
            select(StravaAccount).where(StravaAccount.user_id == current_user.id)
        ).first()
        if other:
            raise HTTPException(
                status_code=409,
                detail="Your account is already connected to a different Strava account.",
            )
        account = StravaAccount(strava_id=strava_id, user_id=current_user.id)

    account.access_token = token_data.get("access_token")
    account.refresh_token = token_data.get("refresh_token")
    account.expires_at = token_data.get("expires_at")
    session.add(account)
    session.commit()
    session.refresh(current_user)
    return own_profile(current_user, session)


@router.get("/callback")
async def callback(
    code: str,
    state: str = "cairn-app://auth/strava",
    session: Session = Depends(get_session),
):
    """Handle Strava OAuth2 callback."""
    link = read_purpose_token(LINK_PURPOSE, state)
    if link:
        # Hand the code to the app, which finishes in finish_link.
        target = link["redirect_uri"]
        require_allowed_redirect(target)
        query = urlencode({"status": "link", "code": code, "state": state})
        return RedirectResponse(url=f"{target}{'&' if '?' in target else '?'}{query}")

    # `state` is caller-controlled: check it before doing anything with the code.
    require_allowed_redirect(state)
    try:
        token_data = strava_service.exchange_code_for_token(code)
        athlete = token_data.get("athlete", {})
        strava_id = athlete.get("id")

        # Find or create strava account
        strava_stmt = select(StravaAccount).where(StravaAccount.strava_id == strava_id)
        strava_acc = session.exec(strava_stmt).first()

        if not strava_acc:
            # Create user first
            display_name = (
                f"{athlete.get('firstname', '')} {athlete.get('lastname', '')}".strip()
            )
            user = User(
                display_name=display_name,
                username=unique_username(display_name, session),
            )
            session.add(user)
            session.flush()

            strava_acc = StravaAccount(strava_id=strava_id, user_id=user.id)
            session.add(strava_acc)
        else:
            user = strava_acc.user

        strava_acc.access_token = token_data.get("access_token")
        strava_acc.refresh_token = token_data.get("refresh_token")
        strava_acc.expires_at = token_data.get("expires_at")

        session.add(strava_acc)
        session.commit()

        # Generate JWT token
        access_token = create_access_token(subject=user.id, version=user.token_version)

        # Redirect back to the app/web using the provided state as target
        separator = "&" if "?" in state else "?"
        # Redirect back to the app/web with ONLY the token and status
        # This is safer as the frontend will fetch the full profile using the token.
        return RedirectResponse(
            url=f"{state}{separator}status=success&token={access_token}"
        )
    except Exception as e:
        logger.error(f"OAuth Error: {e}")
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/sync")
async def sync_activities(
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user),
):
    """Manually trigger a sync of recent Strava activities."""
    strava_stmt = select(StravaAccount).where(StravaAccount.user_id == current_user.id)
    strava_acc = session.exec(strava_stmt).first()

    if not strava_acc or not strava_acc.access_token:
        raise HTTPException(status_code=400, detail="Strava account not linked")

    try:
        access_token = strava_service.get_valid_access_token(strava_acc, session)
    except strava_service.StravaTokenError:
        logger.warning(f"Could not refresh Strava token for user {current_user.id}")
        raise HTTPException(
            status_code=400,
            detail="Your Strava connection has expired. Please reconnect Strava.",
        )

    try:
        logger.info(f"Starting sync for user {current_user.id}")
        activities = strava_service.get_recent_activities(access_token)
        logger.info(f"Found {len(activities)} recent activities from Strava")
        synced_count = 0

        for act in activities:
            activity_id = act.get("id")
            # Check if already exists
            existing = session.exec(
                select(Activity).where(Activity.strava_activity_id == int(activity_id))
            ).first()

            if existing:
                # Update social stats even if activity exists
                existing.reactions_count = act.get("kudos_count", 0)
                existing.comments_count = act.get("comment_count", 0)
                session.add(existing)

                # If it exists but hasn't matched a trail yet, and it's not ignored, try matching again
                if not existing.canonical_route_id and not existing.is_ignored:
                    if existing.sport_type in ["Hike", "Walk"]:
                        logger.info(f"Re-attempting match for activity {activity_id}")
                        match_activity_to_route(existing.id, session=session)
                continue

            logger.info(f"Processing new activity {activity_id} ({act.get('type')})")

            # Fetch stream and process
            stream_data = get_activity_stream(activity_id, access_token)
            wkt = stream_to_wkt(stream_data)

            if wkt:
                # Parse start date
                start_date = None
                if act.get("start_date"):
                    try:
                        start_date = datetime.fromisoformat(
                            act.get("start_date").replace("Z", "+00:00")
                        )
                    except Exception:
                        pass

                new_activity = Activity(
                    user_id=current_user.id,
                    strava_activity_id=int(activity_id),
                    raw_polyline=wkt,
                    name=act.get("name"),
                    sport_type=act.get("sport_type") or act.get("type"),
                    distance=act.get("distance"),
                    moving_time=act.get("moving_time"),
                    start_date=start_date,
                    notes=act.get("description"),
                    reactions_count=act.get("kudos_count", 0),
                    comments_count=act.get("comment_count", 0),
                )
                session.add(new_activity)
                session.flush()

                # Only attempt matching for hiking activities
                if new_activity.sport_type in ["Hike", "Walk"]:
                    match_activity_to_route(new_activity.id, session=session)

                synced_count += 1

        session.commit()
        return {"status": "ok", "synced": synced_count}
    except Exception as e:
        logger.exception(f"Sync Error for user {current_user.id}")
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/activities")
async def get_user_activities(
    user_id: Optional[uuid.UUID] = None,
    limit: int = 20,
    only_matched: bool = True,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user),
):
    """Fetch a user's activities from the local database."""
    # Use provided user_id for public profiles, but default to current_user
    target_user_id = user_id or current_user.id
    is_own = target_user_id == current_user.id
    if not is_own:
        target = session.get(User, target_user_id)
        follow = session.get(Follow, (current_user.id, target_user_id))
        if not target or (
            target.is_private and not (follow and follow.status == "accepted")
        ):
            raise HTTPException(status_code=403, detail="This profile is private")
        only_matched = True
    stmt = (
        select(Activity)
        .where(Activity.user_id == target_user_id)
        .where(Activity.is_ignored.is_(False))
    )

    if only_matched:
        stmt = stmt.where(Activity.canonical_route_id.is_not(None))

    stmt = stmt.order_by(Activity.start_date.desc()).limit(limit)

    activities = session.exec(stmt).all()

    result = []
    for act in activities:
        act_dict = activity_fields(act, exclude=() if is_own else ("notes",))

        if act.canonical_route:
            act_dict["trail_name"] = act.canonical_route.name
        result.append(act_dict)

    return result


@router.get("/feed")
def get_social_feed(
    limit: int = 20,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user),
):
    """Fetch a social feed for the user, including their own and friends' activities."""
    from sqlalchemy.orm import joinedload

    # Calibration Check: Does current user see scores?
    remaining = hikes_until_scores(current_user, session)
    show_scores = remaining == 0

    # Get IDs of users being followed
    friend_ids_stmt = select(Follow.followed_id).where(
        Follow.follower_id == current_user.id, Follow.status == "accepted"
    )
    friend_ids = session.exec(friend_ids_stmt).all()
    relevant_user_ids = [current_user.id] + list(friend_ids)

    # Each hiker's trail shows once, as their latest hike on it
    latest = (
        select(Activity.id)
        .where(Activity.user_id.in_(relevant_user_ids))
        .where(Activity.is_ignored.is_(False))
        .where(Activity.canonical_route_id.is_not(None))
        .distinct(Activity.user_id, Activity.canonical_route_id)
        .order_by(
            Activity.user_id,
            Activity.canonical_route_id,
            Activity.start_date.desc().nulls_last(),
            Activity.id,
        )
    )

    # Fetch activities: Only those with a UserRouteRating (Ranked)
    stmt = (
        select(Activity)
        .options(joinedload(Activity.user), joinedload(Activity.canonical_route))
        .join(
            UserRouteRating,
            (UserRouteRating.canonical_route_id == Activity.canonical_route_id)
            & (UserRouteRating.user_id == Activity.user_id),
        )
        .where(Activity.id.in_(latest))
        .order_by(
            UserRouteRating.last_ranked_at.desc().nulls_last(),
            Activity.start_date.desc(),
        )
        .limit(limit)
    )
    activities = session.exec(stmt).all()

    # Pre-fetch all relevant ratings to avoid N+1 queries
    route_user_pairs = [
        (act.user_id, act.canonical_route_id)
        for act in activities
        if act.canonical_route_id
    ]
    ratings_dict = {}
    if route_user_pairs:
        from sqlalchemy import tuple_

        ratings_stmt = select(UserRouteRating).where(
            tuple_(UserRouteRating.user_id, UserRouteRating.canonical_route_id).in_(
                route_user_pairs
            )
        )
        ratings = session.exec(ratings_stmt).all()
        ratings_dict = {(r.user_id, r.canonical_route_id): r for r in ratings}

    result = []
    for act in activities:
        act_dict = activity_fields(act)

        # Privacy: Remove Strava notes from public feed
        if "notes" in act_dict:
            del act_dict["notes"]

        act_dict["user_name"] = act.user.display_name

        # Get public comment from pre-fetched ratings
        rating = ratings_dict.get((act.user_id, act.canonical_route_id))
        act_dict["public_comment"] = rating.public_comment if rating else None

        if act.canonical_route:
            act_dict["trail_name"] = act.canonical_route.name
            # Get the actual rating given by THIS user for THIS trail
            user_rating_obj = ratings_dict.get((act.user_id, act.canonical_route_id))

            # Only show scores if the viewer is calibrated
            if show_scores and user_rating_obj:
                raw_rating = user_rating_obj.rating_score
                act_dict["global_rating"] = raw_rating
            else:
                act_dict["global_rating"] = None

        result.append(act_dict)

    return {
        "activities": result,
        "show_scores": show_scores,
        "hikes_until_scores": remaining,
    }


@router.post("/promote")
def promote_activity_to_route(
    activity_id: uuid.UUID,
    route_id: int,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user),
):
    """Manually match an activity to a canonical route."""
    activity = session.get(Activity, activity_id)
    if not activity or activity.user_id != current_user.id:
        raise HTTPException(status_code=404, detail="Activity not found")

    route = session.get(CanonicalRoute, route_id)
    if not route:
        raise HTTPException(status_code=404, detail="Trail not found")

    activity.canonical_route_id = route_id
    session.add(activity)
    session.commit()
    return {"status": "success"}


@router.post("/ignore")
def ignore_activity(
    activity_id: uuid.UUID,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user),
):
    """Mark an activity as ignored."""
    activity = session.get(Activity, activity_id)
    if not activity or activity.user_id != current_user.id:
        raise HTTPException(status_code=404, detail="Activity not found")
    activity.is_ignored = True
    session.add(activity)
    session.commit()
    return {"status": "success"}


@router.post("/restore")
def restore_activity(
    activity_id: uuid.UUID,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user),
):
    """Un-mark an activity as ignored."""
    activity = session.get(Activity, activity_id)
    if not activity or activity.user_id != current_user.id:
        raise HTTPException(status_code=404, detail="Activity not found")
    activity.is_ignored = False
    session.add(activity)
    session.commit()
    return {"status": "success"}


@router.get("/ignored")
async def get_ignored_activities(
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user),
):
    """Fetch all ignored activities for a user."""
    stmt = (
        select(Activity)
        .where(Activity.user_id == current_user.id)
        .where(Activity.is_ignored.is_(True))
        .order_by(Activity.start_date.desc())
    )
    activities = session.exec(stmt).all()
    result = []
    for act in activities:
        result.append(activity_fields(act))
    return result


@router.get("/webhook")
def verify_webhook(
    hub_mode: str = Query(..., alias="hub.mode"),
    hub_challenge: str = Query(..., alias="hub.challenge"),
    hub_verify_token: str = Query(..., alias="hub.verify_token"),
):
    """Verify Strava webhook subscription."""
    if (
        hub_mode == "subscribe"
        and hub_verify_token == settings.STRAVA_WEBHOOK_VERIFY_TOKEN
    ):
        return {"hub.challenge": hub_challenge}
    raise HTTPException(status_code=403, detail="Verification failed")


@router.post("/webhook")
async def webhook_listener(request: Request, session: Session = Depends(get_session)):
    """Receive Strava webhook events."""
    data = await request.json()
    logger.info(f"Received webhook: {data}")

    if data.get("object_type") == "activity" and data.get("aspect_type") == "create":
        activity_id = data.get("object_id")
        strava_athlete_id = data.get("owner_id")

        strava_stmt = select(StravaAccount).where(
            StravaAccount.strava_id == strava_athlete_id
        )
        strava_acc = session.exec(strava_stmt).first()

        if strava_acc and strava_acc.access_token:
            user = strava_acc.user
            try:
                access_token = strava_service.get_valid_access_token(
                    strava_acc, session
                )
                act_data = strava_service.get_activity(activity_id, access_token)
                stream_data = get_activity_stream(activity_id, access_token)
                wkt = stream_to_wkt(stream_data)

                if wkt:
                    start_date = None
                    if act_data.get("start_date"):
                        try:
                            start_date = datetime.fromisoformat(
                                act_data.get("start_date").replace("Z", "+00:00")
                            )
                        except Exception:
                            pass

                    new_activity = Activity(
                        user_id=user.id,
                        strava_activity_id=int(activity_id),
                        raw_polyline=wkt,
                        name=act_data.get("name"),
                        sport_type=act_data.get("sport_type") or act_data.get("type"),
                        distance=act_data.get("distance"),
                        moving_time=act_data.get("moving_time"),
                        start_date=start_date,
                        notes=act_data.get("description"),
                        reactions_count=act_data.get("kudos_count", 0),
                        comments_count=act_data.get("comment_count", 0),
                    )
                    session.add(new_activity)
                    session.flush()

                    if new_activity.sport_type in ["Hike", "Walk"]:
                        match_activity_to_route(new_activity.id, session=session)

                    session.commit()
            except Exception as e:
                logger.error(f"Error processing webhook activity: {e}")
    return {"status": "ok"}
