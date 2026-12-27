"""
The photos hikers put on their reviews. Each is made anew from its pixels, so where and
when it was taken, and everything else a camera writes into a file, is left behind.

A photo's address is signed and stops working after a day or two. It is only given to
someone who may see the review, and an image can't be loaded with a sign-in header.
"""

import hashlib
import hmac
import io
import time
import uuid
from datetime import datetime
from typing import Optional

import numpy as np
from PIL import Image, ImageOps, UnidentifiedImageError
from sqlmodel import Session, select

from app.core.config import settings
from app.models.models import (
    Activity,
    CanonicalRoute,
    HikeReview,
    ReviewPhoto,
    User,
    UserAvatar,
    UserRouteRating,
    as_utc,
    start_of,
)
from app.services.matching import near_line
from app.services.trail_line import TrailLine

MAX_UPLOAD_BYTES = 15 * 1024 * 1024
MAX_PER_REVIEW = 10
# Keeps one account from filling the disk
MAX_PER_HIKER = 500
AVATAR_SIDE = 512
MAX_SIDE = 1600
# Larger than any phone's photo, and small enough to open without running out of memory
MAX_PIXELS = 60_000_000
MAX_ON_TRAIL = 100
# The same distance from the trail as a recording's track is shown from
JOINS_WITHIN_M = 50.0
_DAY = 24 * 60 * 60


class PhotoError(ValueError):
    pass


def cleaned(upload: bytes, square: bool = False) -> bytes:
    """
    The picture as an upright JPEG no larger than needed. With `square`, the middle of
    it, as for a profile picture.
    """
    try:
        with Image.open(io.BytesIO(upload)) as image:
            if image.width * image.height > MAX_PIXELS:
                raise PhotoError("That photo is too large.")
            upright = ImageOps.exif_transpose(image).convert("RGB")
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError):
        raise PhotoError("That file isn't a photo we can read.")
    if square:
        side = min(AVATAR_SIDE, *upright.size)
        upright = ImageOps.fit(upright, (side, side))
    else:
        upright.thumbnail((MAX_SIDE, MAX_SIDE))
    # A new image, so that nothing from the file comes along
    bare = Image.new("RGB", upright.size)
    bare.paste(upright)
    out = io.BytesIO()
    bare.save(out, "JPEG", quality=82)
    return out.getvalue()


def signature(photo_id: uuid.UUID, expires: int) -> str:
    message = f"photo:{photo_id}:{expires}".encode()
    return hmac.new(settings.SECRET_KEY.encode(), message, hashlib.sha256).hexdigest()


def address(photo_id: uuid.UUID, kind: str = "photos") -> str:
    """The same all day, so that apps can keep the picture."""
    expires = (int(time.time()) // _DAY + 2) * _DAY
    path = f"{settings.API_V1_STR}/{kind}/{photo_id}"
    return f"{path}?expires={expires}&signature={signature(photo_id, expires)}"


def spot_on_trail(
    lon: Optional[float], lat: Optional[float], route: CanonicalRoute
) -> Optional[tuple[float, float]]:
    """
    Where a photo was taken, only if that is on the trail. A spot anywhere else could
    be someone's home, so it is not kept.
    """
    if lon is None or lat is None:
        return None
    if not (-180 <= lon <= 180 and -90 <= lat <= 90):  # Also refuses NaN
        return None
    trail = TrailLine.of(route.geometry)
    if not near_line(np.array([[lon, lat]]), trail, JOINS_WITHIN_M)[0]:
        return None
    return lon, lat


def _shown(photo_id: uuid.UUID, hiker: str, taken: Optional[datetime]) -> dict:
    return {
        "id": str(photo_id),
        "url": address(photo_id),
        "credit": hiker,
        # A hike's date goes as its page has it: as UTC, a day could turn into the one before
        "date": taken,
    }


def photos_of(
    activity_id: uuid.UUID, hiker: str, hiked: Optional[datetime], session: Session
) -> list[dict]:
    rows = session.exec(
        select(ReviewPhoto.id, ReviewPhoto.created_at, ReviewPhoto.lon, ReviewPhoto.lat)
        .where(ReviewPhoto.activity_id == activity_id)
        .order_by(ReviewPhoto.created_at, ReviewPhoto.id)
    ).all()
    return [
        {
            **_shown(id, hiker, hiked or as_utc(added)),
            "at": None if lon is None else [lon, lat],
        }
        for id, added, lon, lat in rows
    ]


def public_photos(route_id: int, session: Session) -> list[dict]:
    """The photos on a trail's reviews that everyone may see, the latest hikes first."""
    rows = session.exec(
        select(ReviewPhoto.id, ReviewPhoto.created_at, User.display_name, Activity)
        .join(HikeReview, HikeReview.activity_id == ReviewPhoto.activity_id)
        .join(Activity, Activity.id == HikeReview.activity_id)
        .join(User, User.id == Activity.user_id)
        .join(
            UserRouteRating,
            (UserRouteRating.user_id == Activity.user_id)
            & (UserRouteRating.canonical_route_id == Activity.canonical_route_id),
        )
        .where(
            Activity.canonical_route_id == route_id,
            Activity.is_ignored.is_(False),
            UserRouteRating.is_private.is_(False),
        )
        .order_by(Activity.start_date.desc().nulls_last(), ReviewPhoto.created_at)
        .limit(MAX_ON_TRAIL)
    ).all()
    return [
        _shown(id, name, start_of(activity) or as_utc(added))
        for id, added, name, activity in rows
    ]


def avatar_urls(user_ids, session: Session) -> dict[uuid.UUID, str]:
    """The address of the profile picture of each of these people who has one."""
    rows = session.exec(
        select(UserAvatar.user_id, UserAvatar.updated_at).where(
            UserAvatar.user_id.in_(list(user_ids))
        )
    ).all()
    # The change time makes a new picture a new address, so the old one isn't shown
    return {
        id: f"{address(id, 'avatars')}&v={int(changed.timestamp())}"
        for id, changed in rows
    }
