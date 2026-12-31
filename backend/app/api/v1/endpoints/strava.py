from typing import Optional
from urllib.parse import urlencode

import requests
from fastapi import APIRouter, Depends, Query, HTTPException
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import joinedload
from sqlmodel import Session, select
from app.core.db import get_session
from app.core.config import settings
from app.core.redirects import require_allowed_redirect
from app.services import strava as strava_service
from app.services.blocking import is_blocked
from app.services.review_photos import avatar_urls, photos_by_trail
from app.services.strava import get_activity_stream, read_stream
from app.services.hike_page import hikes_for
from app.services.hikes import set_hidden
from app.services.reviews import averages, settle
from app.services.matching import (
    leave_out_drive,
    match_activity_to_route,
    measure_on_trail,
)
from app.services.ranking_service import (
    hikes_until_scores,
    is_live,
    lock_user,
    visible_to,
)
from app.models.models import (
    User,
    Activity,
    StravaAccount,
    Follow,
    CanonicalRoute,
    HikeReview,
    UserRouteRating,
    activity_fields,
    as_utc,
)
from app.api.deps import get_current_user
import uuid
import logging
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
    if not settings.STRAVA_MOCK and not (
        settings.STRAVA_CLIENT_ID and settings.STRAVA_CLIENT_SECRET
    ):
        raise HTTPException(status_code=503, detail="Strava isn't available yet.")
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
            detail="That Strava account already belongs to another Ometto account.",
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
def callback(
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
                display_name=display_name[:50],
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
        raise HTTPException(
            status_code=400,
            detail="Strava didn't confirm the sign-in. Please try again.",
        )


@router.post("/sync")
def sync_activities(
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
                select(Activity).where(
                    Activity.user_id == current_user.id,
                    Activity.strava_activity_id == int(activity_id),
                )
            ).first()

            if existing:
                # Update social stats even if activity exists
                existing.reactions_count = act.get("kudos_count", 0)
                existing.comments_count = act.get("comment_count", 0)
                session.add(existing)
                session.commit()  # Nothing stays locked while Strava is asked for more

                # If it exists but hasn't matched a trail yet, and it's not ignored, try matching again
                if existing.sport_type in ["Hike", "Walk"]:
                    # Its hiker may just have put it on a trail
                    session.refresh(existing, with_for_update=True)
                    if not existing.canonical_route_id and not existing.is_ignored:
                        logger.info(f"Re-attempting match for activity {activity_id}")
                        match_activity_to_route(existing.id, session=session)
                    session.commit()
                continue

            logger.info(f"Processing new activity {activity_id} ({act.get('type')})")

            # Fetch stream and process
            try:
                stream_data = get_activity_stream(activity_id, access_token)
            except requests.HTTPError as e:
                if e.response is None or e.response.status_code != 404:
                    raise
                continue  # It has no track, as a hike typed into Strava
            track = read_stream(stream_data)

            if track:
                new_id = strava_service.add_activity(
                    session, current_user.id, act, int(activity_id), track
                )
                if not new_id:
                    continue

                # Only attempt matching for hiking activities
                if (act.get("sport_type") or act.get("type")) in ["Hike", "Walk"]:
                    match_activity_to_route(new_id, session=session)
                session.commit()

                synced_count += 1

        session.commit()
        return {"status": "ok", "synced": synced_count}
    except Exception:
        logger.exception(f"Sync Error for user {current_user.id}")
        raise HTTPException(
            status_code=500, detail="Strava sync failed. Please try again."
        )


@router.get("/activities")
def get_user_activities(
    user_id: Optional[uuid.UUID] = None,
    limit: int = Query(20, ge=1, le=100),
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
        if not target or is_blocked(current_user.id, target.id, session):
            raise HTTPException(status_code=403, detail="This profile is private")
        if target.is_private and not (follow and follow.status == "accepted"):
            raise HTTPException(status_code=403, detail="This profile is private")
        only_matched = True
    stmt = (
        select(Activity)
        .options(joinedload(Activity.canonical_route))
        .where(Activity.user_id == target_user_id)
        .where(Activity.is_ignored.is_(False))
    )

    if not is_own:  # Only what they ranked, and let this person see
        stmt = stmt.join(
            UserRouteRating,
            (UserRouteRating.canonical_route_id == Activity.canonical_route_id)
            & (UserRouteRating.user_id == Activity.user_id),
        ).where(visible_to(current_user.id), is_live())

    if only_matched:
        stmt = stmt.where(Activity.canonical_route_id.is_not(None))

    stmt = stmt.order_by(Activity.start_date.desc().nulls_last(), Activity.id).limit(
        limit
    )

    activities = session.exec(stmt).all()

    result = []
    shown = (
        [activity_fields(act) for act in activities]
        if is_own
        else hikes_for(current_user, activities, session)
    )
    for act, act_dict in zip(activities, shown):
        if act.canonical_route:
            act_dict["trail_name"] = act.canonical_route.name
        result.append(act_dict)

    return result


@router.get("/feed")
def get_social_feed(
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user),
):
    """Fetch a social feed for the user, including their own and friends' activities."""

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
        .where(Activity.id.in_(latest), visible_to(current_user.id), is_live())
        .order_by(
            UserRouteRating.last_ranked_at.desc().nulls_last(),
            Activity.start_date.desc(),
            Activity.id,
        )
        .offset(offset)
        # One more than asked for says whether there are older ones
        .limit(limit + 1)
    )
    found = session.exec(stmt).all()
    activities, has_more = found[:limit], len(found) > limit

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

    reviews = {
        review.activity_id: review
        for review in session.exec(
            select(HikeReview).where(
                HikeReview.activity_id.in_([act.id for act in activities])
            )
        ).all()
    }

    # A trail shows once, so with the photos from every hike of it, not only the latest
    photos = photos_by_trail(
        {
            (act.user_id, act.canonical_route_id): act.user.display_name
            for act in activities
        },
        session,
    )
    avatars = avatar_urls({act.user_id for act in activities}, session)
    result = []
    for act, act_dict in zip(activities, hikes_for(current_user, activities, session)):
        act_dict.pop("notes", None)
        act_dict["photos"] = photos.get((act.user_id, act.canonical_route_id), [])
        act_dict["avatar"] = avatars.get(act.user_id)
        act_dict["user_name"] = act.user.display_name

        # Get public comment from pre-fetched ratings
        rating = ratings_dict.get((act.user_id, act.canonical_route_id))
        # What they said of this hike, else of the trail last
        review = reviews.get(act.id) or rating
        act_dict["public_comment"] = review.public_comment if review else None
        posted = reviews[act.id].reviewed_at if act.id in reviews else None
        posted = posted or (rating.last_ranked_at if rating else None)
        act_dict["reviewed_at"] = as_utc(posted) if posted else None
        act_dict["is_private"] = bool(rating and rating.is_private)

        if act.canonical_route:
            act_dict["trail_name"] = act.canonical_route.name
            # Get the actual rating given by THIS user for THIS trail
            user_rating_obj = ratings_dict.get((act.user_id, act.canonical_route_id))

            # The viewer's own stay hidden until they are calibrated
            if user_rating_obj and (show_scores or act.user_id != current_user.id):
                raw_rating = user_rating_obj.rating_score
                act_dict["global_rating"] = raw_rating
            else:
                act_dict["global_rating"] = None

        result.append(act_dict)

    return {
        "has_more": has_more,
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
    # In the same order as an upload, which can be changing this hike's track and trail
    lock_user(current_user, session)
    activity = session.exec(
        select(Activity)
        .where(Activity.id == activity_id, Activity.user_id == current_user.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).first()
    if not activity:
        raise HTTPException(status_code=404, detail="Activity not found")

    route = session.get(CanonicalRoute, route_id)
    if not route:
        raise HTTPException(status_code=404, detail="Trail not found")

    # One recording can be on several trails, but not on one of them twice
    recording = activity.part_of_id or activity.id
    taken = session.exec(
        select(Activity.id).where(
            (Activity.id == recording) | (Activity.part_of_id == recording),
            Activity.id != activity.id,
            Activity.canonical_route_id == route_id,
        )
    ).first()
    if taken:
        raise HTTPException(
            status_code=409, detail="This hike is already on that trail."
        )

    # Its review, if it has one, goes with it
    before = averages(current_user.id, {activity.canonical_route_id, route_id}, session)
    activity.canonical_route_id = route_id
    activity.on_trail_m = activity.on_trail_s = None  # It was for another trail
    activity.is_off_trail = False
    leave_out_drive(activity, route)
    if activity.part_of_id:  # It only has what was on its trail
        whole = session.get(Activity, recording)
        activity.distance, activity.moving_time = measure_on_trail(whole, route)
    session.add(activity)
    settle(current_user.id, before, session)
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
    set_hidden(activity, True, session)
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
    set_hidden(activity, False, session)
    session.commit()
    return {"status": "success"}


@router.get("/ignored")
def get_ignored_activities(
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user),
):
    """Fetch all ignored activities for a user."""
    stmt = (
        select(Activity)
        .where(Activity.user_id == current_user.id)
        .where(Activity.is_ignored.is_(True))
        .where(Activity.part_of_id.is_(None))  # These come back with their recording
        .order_by(Activity.start_date.desc().nulls_last(), Activity.id)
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


class WebhookEvent(BaseModel):
    """The parts of a Strava event that are used."""

    object_type: str = Field(max_length=40)
    aspect_type: str = Field(max_length=40)
    object_id: int = Field(ge=1, lt=2**63)
    owner_id: int = Field(ge=1, lt=2**63)
    subscription_id: Optional[int] = None


@router.post("/webhook")
def webhook_listener(event: WebhookEvent, session: Session = Depends(get_session)):
    """Receive Strava webhook events. A repeated event changes nothing."""
    expected = settings.STRAVA_WEBHOOK_SUBSCRIPTION_ID
    if expected is not None and event.subscription_id != expected:
        raise HTTPException(status_code=403, detail="Unknown subscription")
    # The payload names a person and their hike, so it stays out of the log
    logger.info("Received a Strava webhook event")

    if event.object_type != "activity" or event.aspect_type != "create":
        return {"status": "ok"}
    strava_acc = session.exec(
        select(StravaAccount).where(StravaAccount.strava_id == event.owner_id)
    ).first()
    if not strava_acc or not strava_acc.access_token:
        return {"status": "ok"}
    user_id = strava_acc.user_id
    known = session.exec(
        select(Activity.id).where(
            Activity.user_id == user_id,
            Activity.strava_activity_id == event.object_id,
        )
    ).first()
    if known:
        return {"status": "ok"}

    try:
        access_token = strava_service.get_valid_access_token(strava_acc, session)
        act_data = strava_service.get_activity(event.object_id, access_token)
        stream_data = get_activity_stream(event.object_id, access_token)
        track = read_stream(stream_data)
        if track:
            new_id = strava_service.add_activity(
                session, user_id, act_data, event.object_id, track
            )
            sport = act_data.get("sport_type") or act_data.get("type")
            if new_id and sport in ["Hike", "Walk"]:
                match_activity_to_route(new_id, session=session)
            session.commit()
    except Exception as e:
        session.rollback()
        # Database errors quote the values, so only the kind of error is logged
        logger.error(f"Error processing a webhook activity: {type(e).__name__}")
    return {"status": "ok"}
