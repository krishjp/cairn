"""What hikers have reported, for an admin to answer."""

import uuid

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query
from sqlmodel import Session, delete, func, select

from app.api.deps import get_current_admin_user
from app.core.db import get_session
from app.models.models import (
    Activity,
    CanonicalRoute,
    HikeReview,
    Report,
    ReviewPhoto,
    User,
    UserAvatar,
    UserRouteRating,
    as_utc,
)
from app.services.account_data import delete_account
from app.services.review_photos import avatar_urls, photos_of
from app.services.social_login import revoke_apple_tokens

# Every endpoint here is only for admins
router = APIRouter(dependencies=[Depends(get_current_admin_user)])


def _found(report_id: uuid.UUID, session: Session) -> Report:
    report = session.get(Report, report_id)
    if not report:
        raise HTTPException(status_code=404, detail="That report was already answered.")
    return report


def _close(report: Report, session: Session) -> None:
    """With the others about the same thing, which this answers too."""
    session.exec(
        delete(Report).where(
            Report.reported_id == report.reported_id,
            Report.activity_id == report.activity_id,
        )
    )


@router.get("/reports")
def get_reports(
    limit: int = Query(20, ge=0, le=50), session: Session = Depends(get_session)
):
    """The oldest first, and how many there are."""
    total = session.exec(select(func.count()).select_from(Report)).one()
    result = []
    for report in session.exec(
        select(Report).order_by(Report.created_at).limit(limit)
    ).all():
        user = session.get(User, report.reported_id)
        entry = {
            "id": report.id,
            "reason": report.reason,
            "reported_at": as_utc(report.created_at),
            "user": user.display_name or user.username,
            "username": user.username,
            "avatar": avatar_urls([user.id], session).get(user.id),
            "activity_id": report.activity_id,
            "trail": None,
            "text": None,
            "photos": [],
        }
        activity = report.activity_id and session.get(Activity, report.activity_id)
        if activity:
            route_id = activity.canonical_route_id
            trail = route_id and session.get(CanonicalRoute, route_id)
            review = session.get(HikeReview, activity.id)
            rating = route_id and session.get(UserRouteRating, (user.id, route_id))
            entry["trail"] = trail.name if trail else None
            entry["text"] = (
                (review or rating).public_comment if review or rating else None
            )
            entry["photos"] = photos_of(activity.id, user.display_name, None, session)
        result.append(entry)
    return {"total": total, "reports": result}


@router.post("/reports/{report_id}/dismiss", status_code=204)
def dismiss(report_id: uuid.UUID, session: Session = Depends(get_session)):
    _close(_found(report_id, session), session)
    session.commit()


@router.post("/reports/{report_id}/remove", status_code=204)
def remove_content(report_id: uuid.UUID, session: Session = Depends(get_session)):
    """
    Take down the review's words and photos, or else the profile photo. Scores stay.
    """
    report = _found(report_id, session)
    activity = report.activity_id and session.get(Activity, report.activity_id)
    if activity:
        review = session.get(HikeReview, activity.id)
        if review:
            review.public_comment = None
        if activity.canonical_route_id:
            rating = session.get(
                UserRouteRating, (report.reported_id, activity.canonical_route_id)
            )
            if rating:
                rating.public_comment = None
        session.exec(delete(ReviewPhoto).where(ReviewPhoto.activity_id == activity.id))
    else:
        session.exec(delete(UserAvatar).where(UserAvatar.user_id == report.reported_id))
    _close(report, session)
    session.commit()


@router.post("/reports/{report_id}/delete-account", status_code=204)
def delete_reported(
    report_id: uuid.UUID,
    background: BackgroundTasks,
    session: Session = Depends(get_session),
):
    user = session.get(User, _found(report_id, session).reported_id)
    if user.is_admin:
        raise HTTPException(status_code=400, detail="That account is an admin's.")
    delete_account(user, session)
    background.add_task(revoke_apple_tokens, session.get_bind())
