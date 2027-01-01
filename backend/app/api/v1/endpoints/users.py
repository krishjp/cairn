import json
from datetime import datetime, timedelta

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    HTTPException,
    Query,
    Request,
    Response,
)
from sqlalchemy import case
from sqlalchemy.dialects.postgresql import insert
from sqlmodel import Session, select, update
from typing import List, Optional
import uuid
from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.core.db import get_session
from app.models.models import Block, User, Follow
from app.services.blocking import blocked_with, is_blocked
from app.services.content_filter import REFUSAL, is_refused
from app.api.deps import get_current_user
from app.services.review_photos import avatar_urls
from app.services.profiles import describe_profile
from app.services.account_data import delete_account
from app.services.data_exports import build_export, collect, queue_export, state_of
from app.services.accounts import own_profile
from app.services.social_login import apple_tokens, revoke_apple_tokens

router = APIRouter()

# How long following back is offered with the requests, before it moves out of the way
FOLLOW_BACK_FOR = timedelta(days=7)


class UserUpdate(BaseModel):
    """The only profile fields a user may change; anything else is ignored."""

    model_config = ConfigDict(extra="ignore")

    is_private: Optional[bool] = None
    display_name: Optional[str] = Field(default=None, max_length=50)

    @field_validator("display_name")
    @classmethod
    def clean_name(cls, value: Optional[str]) -> Optional[str]:
        """As at sign-up: a name is never blank."""
        if value is None:
            return None
        value = " ".join(value.split())
        if not value:
            raise ValueError("Enter a name.")
        return value


class OwnProfile(BaseModel):
    """A user's own profile. `email` is private, so never return this for other users."""

    id: uuid.UUID
    display_name: Optional[str]
    username: str
    is_private: bool
    is_admin: bool
    email: Optional[str]
    # Such as "email" and "google"
    sign_in_methods: List[str]
    strava_linked: bool
    # The address of their profile picture, if they have one
    avatar: Optional[str] = None


@router.get("/me", response_model=OwnProfile)
def get_my_profile(
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
):
    """Get current user's profile."""
    return own_profile(current_user, session)


@router.patch("/me", response_model=OwnProfile)
def update_my_profile(
    user_update: UserUpdate,
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
):
    """Update current user's profile."""
    changes = user_update.model_dump(exclude_unset=True)
    changes = {key: value for key, value in changes.items() if value is not None}
    if is_refused(changes.get("display_name")):
        raise HTTPException(status_code=400, detail=REFUSAL)
    # Another change may have been made since the account was read. Locked, so that
    # nobody can follow it meanwhile as what it was before.
    session.refresh(current_user, with_for_update=True)
    goes_private = changes.get("is_private") and not current_user.is_private
    for key, value in changes.items():
        setattr(current_user, key, value)
    if changes.get("is_private") is False:  # Nobody needs approval any more
        for follow in session.exec(
            select(Follow).where(
                Follow.followed_id == current_user.id, Follow.status == "pending"
            )
        ).all():
            follow.status = "accepted"
            follow.accepted_at = datetime.utcnow()
            session.add(follow)
    if goes_private:
        _ask_again_about_followers(current_user, session)

    session.add(current_user)
    session.commit()
    session.refresh(current_user)
    return own_profile(current_user, session)


def _ask_again_about_followers(user: User, session: Session) -> None:
    """
    Anyone could follow the account while it was public, so nobody approved these
    followers. They become requests, except the ones this person follows back.
    """
    followed = select(Follow.followed_id).where(
        Follow.follower_id == user.id, Follow.status == "accepted"
    )
    session.exec(
        update(Follow)
        .where(
            Follow.followed_id == user.id,
            Follow.status == "accepted",
            Follow.follower_id.not_in(followed),
        )
        .values(status="pending")
        .execution_options(synchronize_session="fetch")
    )


async def _read_body(request: Request) -> bytes:
    return await request.body()


@router.delete("/me", status_code=204)
def delete_my_account(
    background: BackgroundTasks,
    body: bytes = Depends(_read_body),
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
):
    """Delete the account and everything in it. Trails and sections stay."""
    try:
        data = json.loads(body)
    except (ValueError, RecursionError):
        data = None
    if not isinstance(data, dict) or data.get("confirm") != "DELETE":
        raise HTTPException(
            status_code=400,
            detail='To delete your account, send {"confirm": "DELETE"}.',
        )
    tokens = apple_tokens(current_user.id, session)
    delete_account(current_user, session)
    if tokens:
        background.add_task(revoke_apple_tokens, tokens)


@router.post("/me/export", status_code=202)
def ask_for_my_data(
    background: BackgroundTasks,
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
):
    """Start preparing everything this person gave Ometto, to collect when ready."""
    asked = queue_export(current_user.id, session)
    if asked:
        background.add_task(build_export, current_user.id, asked, session.get_bind())
    return {"status": "preparing", "expires_at": None}


@router.get("/me/export/status")
def my_data_status(
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
):
    return state_of(current_user.id, session)


@router.get("/me/export")
def export_my_data(
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
):
    """The prepared file."""
    data = collect(current_user.id, session)
    if data is None:
        raise HTTPException(status_code=404, detail="Your download isn't ready.")
    return Response(
        data,
        media_type="application/json",
        headers={"Content-Disposition": 'attachment; filename="ometto-export.json"'},
    )


@router.get("/search", response_model=List[dict])
def search_users(
    query: str = Query(..., min_length=1),
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user),
):
    """Search for users by display name or username."""
    from sqlalchemy import or_

    # `%` and `_` in what was typed are letters to find, not wildcards
    matches = or_(
        User.display_name.icontains(query, autoescape=True),
        User.username.icontains(query, autoescape=True),
    )
    stmt = (
        select(User)
        .where(
            matches,
            User.id != current_user.id,
            User.id.not_in(blocked_with(current_user.id)),
        )
        .limit(20)
    )
    users = session.exec(stmt).all()

    result = []
    pictures = avatar_urls([u.id for u in users], session)
    for user in users:
        # Check follow status
        follow_stmt = select(Follow).where(
            Follow.follower_id == current_user.id, Follow.followed_id == user.id
        )
        follow = session.exec(follow_stmt).first()

        result.append(
            {
                "id": user.id,
                "display_name": user.display_name,
                "username": user.username,
                "avatar": pictures.get(user.id),
                "is_private": user.is_private,
                "follow_status": follow.status if follow else None,
            }
        )
    return result


@router.get("/{user_id}/profile", response_model=dict)
def get_profile(
    user_id: uuid.UUID,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user),
):
    """A hiker's page, as this person may see it."""
    user = session.get(User, user_id)
    # Whoever was blocked isn't told: to them this person is gone
    if not user or session.get(Block, (user_id, current_user.id)):
        raise HTTPException(status_code=404, detail="User not found.")
    return describe_profile(user, current_user, session)


@router.post("/follow/{user_id}")
def follow_user(
    user_id: uuid.UUID,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user),
):
    """Send a follow request or follow a public user."""
    if user_id == current_user.id:
        raise HTTPException(status_code=400, detail="You cannot follow yourself.")

    # Locked, so that it can't go private between this check and the follow
    target_user = session.exec(
        select(User)
        .where(User.id == user_id)
        .with_for_update(read=True)
        .execution_options(populate_existing=True)
    ).first()
    if not target_user or is_blocked(current_user.id, user_id, session):
        raise HTTPException(status_code=404, detail="User not found.")

    status = "accepted" if not target_user.is_private else "pending"
    # In one step, since a double tap sends this twice at once. Following again is only
    # news if the account went public since the request.
    status = session.exec(
        insert(Follow)
        .values(
            follower_id=current_user.id,
            followed_id=user_id,
            status=status,
            created_at=datetime.utcnow(),
        )
        .on_conflict_do_update(
            index_elements=["follower_id", "followed_id"],
            set_={
                "status": case((Follow.status == "accepted", "accepted"), else_=status)
            },
        )
        .returning(Follow.status)
    ).scalar_one()
    session.commit()
    return {"status": status}


@router.post("/unfollow/{user_id}")
def unfollow_user(
    user_id: uuid.UUID,
    pending_only: bool = False,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user),
):
    """
    Unfollow a user or cancel a request. With `pending_only`, only a request is
    removed: one approved meanwhile stays, and `status` says so.
    """
    follow_stmt = (
        select(Follow)
        .where(Follow.follower_id == current_user.id, Follow.followed_id == user_id)
        .with_for_update()
    )
    follow = session.exec(follow_stmt).first()
    if follow and pending_only and follow.status != "pending":
        return {"message": "Already approved.", "status": follow.status}
    if follow:
        session.delete(follow)
        session.commit()
    return {"message": "Unfollowed successfully.", "status": None}


@router.get("/requests", response_model=List[dict])
def get_follow_requests(
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user),
):
    """List pending follow requests for the current user."""
    stmt = (
        select(Follow, User)
        .join(User, Follow.follower_id == User.id)
        .where(Follow.followed_id == current_user.id, Follow.status == "pending")
    )
    results = session.exec(stmt).all()

    pictures = avatar_urls([user.id for _, user in results], session)
    return [
        {
            "avatar": pictures.get(user.id),
            "follower_id": user.id,
            "display_name": user.display_name,
            "username": user.username,
            "created_at": follow.created_at,
        }
        for follow, user in results
    ]


@router.get("/follow-backs", response_model=dict)
def get_follow_backs(
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user),
):
    """
    Those whose request you approved and don't follow or ask to: `recent` ones, and
    those from longer ago, which the app keeps out of the way.
    """
    mine = select(Follow.followed_id).where(Follow.follower_id == current_user.id)
    rows = session.exec(
        select(Follow, User)
        .join(User, Follow.follower_id == User.id)
        .where(
            Follow.followed_id == current_user.id,
            Follow.status == "accepted",
            Follow.accepted_at.is_not(None),
            Follow.follower_id.not_in(mine),
        )
        .order_by(Follow.accepted_at.desc(), User.id)
    ).all()
    pictures = avatar_urls([user.id for _, user in rows], session)
    since = datetime.utcnow() - FOLLOW_BACK_FOR
    result = {"recent": [], "earlier": []}
    for follow, user in rows:
        result["recent" if follow.accepted_at > since else "earlier"].append(
            {
                "id": user.id,
                "display_name": user.display_name,
                "username": user.username,
                "avatar": pictures.get(user.id),
            }
        )
    return result


def _lock_follower(
    follower_id: uuid.UUID, status: str, user: User, session: Session
) -> Optional[Follow]:
    """
    Held until the commit, so that of several answers sent at once the first counts,
    and the others find it gone.
    """
    return session.exec(
        select(Follow)
        .where(
            Follow.follower_id == follower_id,
            Follow.followed_id == user.id,
            Follow.status == status,
        )
        .with_for_update()
    ).first()


@router.post("/requests/{follower_id}/approve")
def approve_request(
    follower_id: uuid.UUID,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user),
):
    """Approve a follow request."""
    follow = _lock_follower(follower_id, "pending", current_user, session)
    if not follow:
        raise HTTPException(status_code=404, detail="Follow request not found.")

    follow.status = "accepted"
    follow.accepted_at = datetime.utcnow()
    session.add(follow)
    session.commit()
    return {"message": "Request approved."}


@router.post("/requests/{follower_id}/reject")
def reject_request(
    follower_id: uuid.UUID,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user),
):
    """Reject a follow request."""
    follow = _lock_follower(follower_id, "pending", current_user, session)
    if not follow:
        raise HTTPException(status_code=404, detail="Follow request not found.")

    session.delete(follow)
    session.commit()
    return {"message": "Request rejected."}


@router.delete("/followers/{follower_id}")
def remove_follower(
    follower_id: uuid.UUID,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user),
):
    """Remove a user from your followers."""
    follow = _lock_follower(follower_id, "accepted", current_user, session)
    if follow:
        session.delete(follow)
        session.commit()
    return {"message": "Follower removed."}


@router.get("/friends", response_model=dict)
def get_friends(
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user),
):
    """Get list of users you follow and users who follow you."""
    # Users I follow
    following_stmt = (
        select(User)
        .join(Follow, Follow.followed_id == User.id)
        .where(Follow.follower_id == current_user.id, Follow.status == "accepted")
    )
    following = session.exec(following_stmt).all()

    # Users who follow me
    followers_stmt = (
        select(User)
        .join(Follow, Follow.follower_id == User.id)
        .where(Follow.followed_id == current_user.id, Follow.status == "accepted")
    )
    followers = session.exec(followers_stmt).all()

    # Pending requests I sent
    sent_stmt = (
        select(User)
        .join(Follow, Follow.followed_id == User.id)
        .where(Follow.follower_id == current_user.id, Follow.status == "pending")
    )
    sent = session.exec(sent_stmt).all()

    pictures = avatar_urls([u.id for u in [*following, *followers, *sent]], session)

    def listed(people) -> list:
        return [
            {
                "id": u.id,
                "display_name": u.display_name,
                "username": u.username,
                "avatar": pictures.get(u.id),
            }
            for u in people
        ]

    return {
        "following": listed(following),
        "followers": listed(followers),
        "sent": listed(sent),
    }
