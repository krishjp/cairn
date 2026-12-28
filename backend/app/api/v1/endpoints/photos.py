import hmac
import threading
import time
import uuid
from collections import defaultdict, deque
from datetime import datetime
from typing import NamedTuple, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from sqlmodel import Session, func, select
from starlette.datastructures import UploadFile

from app.api.deps import get_current_user
from app.core.db import get_session
from app.models.models import (
    Activity,
    CanonicalRoute,
    HikeReview,
    ReviewPhoto,
    User,
    UserAvatar,
)
from app.services.ranking_service import lock_user
from app.services.photo_quality import quality
from app.services.review_photos import (
    MAX_PER_HIKER,
    MAX_PER_REVIEW,
    MAX_UPLOAD_BYTES,
    PhotoError,
    address,
    avatar_urls,
    cleaned,
    offer_cover,
    preview_of,
    signature,
    spot_on_trail,
)

router = APIRouter()
# What surrounds the file in an upload
OVERHEAD_BYTES = 64 * 1024
# Opening a large photo takes much memory, so only this many are opened at once
_opening = threading.BoundedSemaphore(2)
WAIT_S = 10
# Uploads each person may try in ten minutes, whether or not they are kept
MAX_TRIES = 40
TRIES_WINDOW_S = 600
_tries: dict[uuid.UUID, deque] = defaultdict(deque)
_tries_lock = threading.Lock()


def _count_try(user_id: uuid.UUID) -> None:
    now = time.monotonic()
    with _tries_lock:
        tries = _tries[user_id]
        while tries and now - tries[0] > TRIES_WINDOW_S:
            tries.popleft()
        if len(tries) >= MAX_TRIES:
            raise HTTPException(
                status_code=429,
                detail="Too many uploads. Please wait a few minutes.",
                headers={"Retry-After": str(TRIES_WINDOW_S)},
            )
        tries.append(now)


def _clean(upload: bytes, square: bool = False) -> bytes:
    if not _opening.acquire(timeout=WAIT_S):
        raise HTTPException(
            status_code=503,
            detail="Ometto is busy with other photos. Please try again shortly.",
            headers={"Retry-After": "30"},
        )
    try:
        return cleaned(upload, square)
    except PhotoError as e:
        raise HTTPException(status_code=400, detail=str(e))
    finally:
        _opening.release()


class Upload(NamedTuple):
    data: bytes
    # Where the phone says it was taken
    lon: Optional[float] = None
    lat: Optional[float] = None


def _number(value) -> Optional[float]:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


async def _read_photo(request: Request, _: User = Depends(get_current_user)) -> Upload:
    """The uploaded file, refusing big ones before any of the body is read."""
    too_large = HTTPException(status_code=413, detail="Photos can be up to 15 MB.")
    try:
        length = int(request.headers["content-length"])
    except (KeyError, ValueError):
        raise HTTPException(status_code=411, detail="Content-Length is required")
    if length > MAX_UPLOAD_BYTES + OVERHEAD_BYTES:
        raise too_large
    async with request.form(max_files=1, max_fields=3) as form:
        file = form.get("file")
        if not isinstance(file, UploadFile):
            raise HTTPException(status_code=400, detail="Choose a photo to add.")
        data = await file.read()
        lon, lat = _number(form.get("lon")), _number(form.get("lat"))
    if len(data) > MAX_UPLOAD_BYTES:
        raise too_large
    return Upload(data, lon, lat)


def _check_room(activity_id: uuid.UUID, user: User, session: Session) -> None:
    if not session.get(HikeReview, activity_id):
        raise HTTPException(status_code=409, detail="Review this hike first.")
    on_review = session.exec(
        select(func.count(ReviewPhoto.id)).where(ReviewPhoto.activity_id == activity_id)
    ).one()
    if on_review >= MAX_PER_REVIEW:
        raise HTTPException(
            status_code=409, detail=f"A review can have {MAX_PER_REVIEW} photos."
        )
    in_all = session.exec(
        select(func.count(ReviewPhoto.id))
        .join(Activity, Activity.id == ReviewPhoto.activity_id)
        .where(Activity.user_id == user.id)
    ).one()
    if in_all >= MAX_PER_HIKER:
        raise HTTPException(
            status_code=409,
            detail=f"You have {MAX_PER_HIKER} photos. Remove some to add more.",
        )


@router.post("/activities/{activity_id}/photos")
def add_photo(
    activity_id: uuid.UUID,
    upload: Upload = Depends(_read_photo),
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
):
    """Add a photo to the caller's review of a hike."""
    _count_try(current_user.id)
    activity = session.get(Activity, activity_id)
    if not activity or activity.user_id != current_user.id:
        raise HTTPException(status_code=404, detail="Hike not found")
    _check_room(activity_id, current_user, session)  # Before the costly part
    session.commit()  # Holds nothing in the database while the photo is opened
    data = _clean(upload.data)
    lock_user(current_user, session)  # So that uploads at once can't pass the limit
    _check_room(activity_id, current_user, session)
    route = session.get(CanonicalRoute, activity.canonical_route_id)
    spot = route and spot_on_trail(upload.lon, upload.lat, route)
    lon, lat = spot or (None, None)
    photo = ReviewPhoto(
        activity_id=activity_id, data=data, quality=quality(data), lon=lon, lat=lat
    )
    session.add(photo)
    session.commit()
    if route:
        offer_cover(activity.canonical_route_id, session, photo.id)
    return {"id": str(photo.id), "url": address(photo.id)}


@router.put("/me/avatar")
def set_avatar(
    upload: Upload = Depends(_read_photo),
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
):
    """Add or change the caller's profile picture."""
    _count_try(current_user.id)
    data = _clean(upload.data, square=True)
    lock_user(current_user, session)
    avatar = session.get(UserAvatar, current_user.id) or UserAvatar(
        user_id=current_user.id, data=data
    )
    avatar.data, avatar.updated_at = data, datetime.utcnow()
    session.add(avatar)
    session.commit()
    return {"url": avatar_urls([current_user.id], session)[current_user.id]}


@router.delete("/me/avatar")
def delete_avatar(
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
):
    avatar = session.get(UserAvatar, current_user.id)
    if avatar:
        session.delete(avatar)
        session.commit()
    return {"status": "deleted"}


@router.delete("/photos/{photo_id}")
def delete_photo(
    photo_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
):
    photo = session.get(ReviewPhoto, photo_id)
    owner = photo and session.get(Activity, photo.activity_id).user_id
    if not photo or (owner != current_user.id and not current_user.is_admin):
        raise HTTPException(status_code=404, detail="Photo not found")
    session.delete(photo)
    session.commit()
    return {"status": "deleted"}


def _picture(id: uuid.UUID, expires: int, given: str, data, resize=None) -> Response:
    valid = hmac.compare_digest(given.encode(), signature(id, expires).encode())
    if not valid or expires < time.time():
        raise HTTPException(status_code=403, detail="That link has expired.")
    found = data()
    if not found:
        raise HTTPException(status_code=404, detail="Photo not found")
    return Response(
        resize(found.data) if resize else found.data,
        media_type="image/jpeg",
        headers={"Cache-Control": "private, max-age=86400"},
    )


@router.get("/photos/{photo_id}")
def get_photo(
    photo_id: uuid.UUID,
    expires: int,
    signature_given: str = Query("", alias="signature"),
    size: Optional[str] = None,
    session: Session = Depends(get_session),
):
    return _picture(
        photo_id,
        expires,
        signature_given,
        lambda: session.get(ReviewPhoto, photo_id),
        preview_of if size == "preview" else None,
    )


@router.get("/avatars/{user_id}")
def get_avatar(
    user_id: uuid.UUID,
    expires: int,
    signature_given: str = Query("", alias="signature"),
    session: Session = Depends(get_session),
):
    return _picture(
        user_id,
        expires,
        signature_given,
        lambda: session.get(UserAvatar, user_id),
    )
