"""Closures that parks publish, for an admin to answer. See services.closures."""

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlmodel import Session

from app.api.deps import get_current_admin_user
from app.core.db import get_session
from app.services.closures import (
    SuggestionError,
    dismiss_closure,
    end_closure,
    publish_closure,
    waiting_closures,
)
from app.services.notices import NoticeError, NoticeText, check_notice

# Every endpoint here is only for admins
router = APIRouter(dependencies=[Depends(get_current_admin_user)])


class Answer(BaseModel):
    """`version` is the one sent with the suggestion, in case it changed meanwhile."""

    version: int


class Published(NoticeText, Answer):
    pass


@router.get("/closures")
def get_closures(
    limit: int = Query(20, ge=0, le=50), session: Session = Depends(get_session)
):
    """Closures to publish, change or end, and how many there are."""
    return waiting_closures(limit, session)


@router.post("/closures/{suggestion_id}/publish")
def publish(
    suggestion_id: int, notice: Published, session: Session = Depends(get_session)
):
    """Show hikers this notice, which the admin may have changed."""
    try:
        return publish_closure(suggestion_id, notice.version, notice, session)
    except (SuggestionError, NoticeError) as e:
        raise HTTPException(status_code=e.status, detail=str(e))


@router.post("/closures/{suggestion_id}/end")
def end(suggestion_id: int, answer: Answer, session: Session = Depends(get_session)):
    """End the notice of a closure that the park no longer has."""
    try:
        end_closure(suggestion_id, answer.version, session)
    except SuggestionError as e:
        raise HTTPException(status_code=e.status, detail=str(e))
    return {"status": "success"}


@router.post("/closures/{suggestion_id}/dismiss")
def dismiss(
    suggestion_id: int, answer: Answer, session: Session = Depends(get_session)
):
    """Leave the trail's notices as they are, until the closure changes."""
    try:
        dismiss_closure(suggestion_id, answer.version, session)
    except SuggestionError as e:
        raise HTTPException(status_code=e.status, detail=str(e))
    return {"status": "success"}


@router.post("/notices/{notice_id}/checked")
def checked(notice_id: int, session: Session = Depends(get_session)):
    """The admin has read the notice's page today, and it still holds."""
    try:
        return check_notice(notice_id, session)
    except NoticeError as e:
        raise HTTPException(status_code=e.status, detail=str(e))
