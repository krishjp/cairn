"""Reporting what others post, and blocking them."""

import uuid
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlmodel import Session, delete, or_, select

from app.api.deps import get_current_user
from app.core.db import get_session
from app.models.models import Activity, Block, Follow, Report, User
from app.services.hike_page import describe_hike
from app.services.ranking_service import lock_user
from app.services.review_photos import avatar_urls

router = APIRouter()


class NewReport(BaseModel):
    """A hike, with its review and photos, or else a person's name and profile photo."""

    activity_id: Optional[uuid.UUID] = None
    user_id: Optional[uuid.UUID] = None
    reason: Literal["offensive", "harassment", "spam", "dangerous", "other"]


@router.post("/reports", status_code=204)
def report(
    body: NewReport,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user),
):
    lock_user(current_user, session)  # So that a double tap adds one
    if body.activity_id:
        # Only what they can see, so that this tells them nothing
        if not describe_hike(body.activity_id, current_user, session):
            raise HTTPException(status_code=404, detail="Hike not found.")
        reported_id = session.get(Activity, body.activity_id).user_id
    else:
        if not body.user_id or not session.get(User, body.user_id):
            raise HTTPException(status_code=404, detail="User not found.")
        reported_id = body.user_id
    if reported_id == current_user.id:
        raise HTTPException(status_code=400, detail="You can't report yourself.")
    found = session.exec(
        select(Report).where(
            Report.reporter_id == current_user.id,
            Report.reported_id == reported_id,
            Report.activity_id == body.activity_id,
        )
    ).first()
    if found:
        found.reason = body.reason
    session.add(
        found
        or Report(
            reporter_id=current_user.id,
            reported_id=reported_id,
            activity_id=body.activity_id,
            reason=body.reason,
        )
    )
    session.commit()


@router.get("/blocks")
def blocked_hikers(
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user),
):
    users = session.exec(
        select(User)
        .join(Block, Block.blocked_id == User.id)
        .where(Block.blocker_id == current_user.id)
        .order_by(Block.created_at.desc())
    ).all()
    pictures = avatar_urls([u.id for u in users], session)
    return [
        {
            "id": u.id,
            "display_name": u.display_name,
            "username": u.username,
            "avatar": pictures.get(u.id),
        }
        for u in users
    ]


@router.post("/blocks/{user_id}", status_code=204)
def block(
    user_id: uuid.UUID,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user),
):
    """Block them, and end any follows and requests between the two."""
    if user_id == current_user.id:
        raise HTTPException(status_code=400, detail="You can't block yourself.")
    if not session.get(User, user_id):
        raise HTTPException(status_code=404, detail="User not found.")
    lock_user(current_user, session)
    if not session.get(Block, (current_user.id, user_id)):
        session.add(Block(blocker_id=current_user.id, blocked_id=user_id))
    pair = (current_user.id, user_id)
    session.exec(
        delete(Follow).where(
            or_(Follow.follower_id == pair[0], Follow.follower_id == pair[1]),
            or_(Follow.followed_id == pair[0], Follow.followed_id == pair[1]),
        )
    )
    session.commit()


@router.delete("/blocks/{user_id}", status_code=204)
def unblock(
    user_id: uuid.UUID,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user),
):
    found = session.get(Block, (current_user.id, user_id))
    if found:
        session.delete(found)
        session.commit()
