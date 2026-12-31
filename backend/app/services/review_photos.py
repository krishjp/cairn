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
from sqlalchemy import tuple_
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import selectinload
from sqlmodel import Session, select

from app.core.config import settings
from app.models.models import (
    Activity,
    SOURCE_STRAVA,
    CanonicalRoute,
    HikeReview,
    ReviewPhoto,
    TrailCover,
    User,
    UserAvatar,
    UserRouteRating,
    as_utc,
    day_of,
    start_of,
)
from app.services.blocking import blocked_with
from app.services.matching import near_line
from app.services.ranking_service import visible_to
from app.services.trail_line import TrailLine

MAX_UPLOAD_BYTES = 15 * 1024 * 1024
MAX_PER_REVIEW = 10
# Keeps one account from filling the disk
MAX_PER_HIKER = 500
AVATAR_SIDE = 512
MAX_SIDE = 1600
# About as wide as a phone shows a photo in a list
PREVIEW_SIDE = 720
# Larger than any phone's photo, and small enough to open without running out of memory
MAX_PIXELS = 60_000_000
MAX_ON_TRAIL = 100
# Another photo takes a trail's cover only by being this much better
COVER_MARGIN = 0.05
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


def preview_address(photo_id: uuid.UUID) -> str:
    """Of a small copy, for lists. Whoever may see the photo may see it."""
    return f"{address(photo_id)}&size=preview"


def preview_of(data: bytes) -> bytes:
    with Image.open(io.BytesIO(data)) as image:
        image.draft("RGB", (PREVIEW_SIDE, PREVIEW_SIDE))  # Opens it smaller, quickly
        image.thumbnail((PREVIEW_SIDE, PREVIEW_SIDE))
        out = io.BytesIO()
        image.save(out, "JPEG", quality=72)
    return out.getvalue()


def photos_by_hike(
    hikers: dict[uuid.UUID, str], session: Session
) -> dict[uuid.UUID, list[dict]]:
    """
    The photos on each of these hikes, given with their hikers' names, for a list of
    reviews. Only give it hikes whose reviews the person may see.
    """
    rows = session.exec(
        select(ReviewPhoto.id, ReviewPhoto.activity_id)
        .where(ReviewPhoto.activity_id.in_(list(hikers)))
        .order_by(ReviewPhoto.created_at, ReviewPhoto.id)
    ).all()
    result: dict[uuid.UUID, list[dict]] = {}
    for id, hike in rows:
        shown = {"id": str(id), "url": address(id), "preview": preview_address(id)}
        result.setdefault(hike, []).append(
            {**shown, "credit": hikers[hike], "hike": str(hike)}
        )
    return result


def photos_by_trail(
    hikers: dict[tuple[uuid.UUID, int], str], session: Session
) -> dict[tuple[uuid.UUID, int], list[dict]]:
    """
    The photos from all of each hiker's hikes of a trail, the latest hike's first, for a
    list with one entry for the trail. Given (hiker, trail) pairs with the hikers' names.
    Only give it trails whose reviews the person may see.
    """
    if not hikers:
        return {}
    hikes = session.exec(
        select(Activity.id, Activity.user_id, Activity.canonical_route_id)
        .where(
            tuple_(Activity.user_id, Activity.canonical_route_id).in_(list(hikers)),
            Activity.is_ignored.is_(False),
        )
        .order_by(Activity.start_date.desc().nulls_last(), Activity.id)
    ).all()
    photos = photos_by_hike(
        {hike: hikers[(hiker, route)] for hike, hiker, route in hikes}, session
    )
    result: dict[tuple[uuid.UUID, int], list[dict]] = {}
    for hike, hiker, route in hikes:
        result.setdefault((hiker, route), []).extend(photos.get(hike, []))
    return {trail: shown[:MAX_PER_REVIEW] for trail, shown in result.items()}


def _public(route_id: int):
    """The photos on a trail's reviews that everyone may see."""
    return (
        select(
            ReviewPhoto.id,
            ReviewPhoto.created_at,
            ReviewPhoto.quality,
            User.display_name,
            Activity,
        )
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
    )


def _best(route_id: int, session: Session):
    """The best scored of all of them, the earliest of equals."""
    return session.exec(
        _public(route_id)
        .order_by(ReviewPhoto.quality.desc().nulls_last(), ReviewPhoto.created_at)
        .limit(1)
    ).first()


def _stored_cover(route_id: int, session: Session):
    """The cover as last chosen, unless it may no longer be shown."""
    chosen = session.get(TrailCover, route_id)
    if not chosen:
        return None
    return session.exec(
        _public(route_id).where(ReviewPhoto.id == chosen.photo_id)
    ).first()


def _keep_cover(route_id: int, photo_id: uuid.UUID, session: Session) -> None:
    # Its own transaction, as this is also done while a page is being read. Two at
    # once may both choose, and the later one stands
    chosen = insert(TrailCover).values(canonical_route_id=route_id, photo_id=photo_id)
    with Session(session.get_bind()) as own:
        own.exec(
            chosen.on_conflict_do_update(
                index_elements=["canonical_route_id"], set_={"photo_id": photo_id}
            )
        )
        own.commit()


def _cover(route_id: int, session: Session):
    """The trail's cover, chosen anew only if there is none that may be shown."""
    cover = _stored_cover(route_id, session)
    if not cover:
        cover = _best(route_id, session)
        if cover:
            _keep_cover(route_id, cover[0], session)
    return cover


def offer_cover(
    route_id: int, session: Session, photo_id: Optional[uuid.UUID] = None
) -> None:
    """
    Makes a photo the trail's cover if it is clearly better than the one there.
    Without a photo, as when reviews have just been made public, the best one.
    """
    current = _stored_cover(route_id, session)
    if not current:
        _cover(route_id, session)
        return
    if photo_id:
        new = session.exec(_public(route_id).where(ReviewPhoto.id == photo_id)).first()
    else:
        new = _best(route_id, session)
    if new and (new[2] or 0) > (current[2] or 0) + COVER_MARGIN:
        _keep_cover(route_id, new[0], session)


def public_photos(route_id: int, viewer_id: uuid.UUID, session: Session) -> list[dict]:
    """
    The photos on a trail's reviews that everyone may see: the cover, then the rest
    with the latest hikes first. Leaves out anyone the viewer has blocked, or who has
    blocked them.
    """
    blocked = set(session.exec(blocked_with(viewer_id)).scalars())
    rows = session.exec(
        _public(route_id)
        .where(Activity.user_id.not_in(blocked))
        .order_by(Activity.start_date.desc().nulls_last(), ReviewPhoto.created_at)
        .limit(MAX_ON_TRAIL)
    ).all()
    cover = _cover(route_id, session) if rows else None
    if cover and cover[4].user_id not in blocked:
        others = [row for row in rows if row[0] != cover[0]]
        rows = [cover, *others][:MAX_ON_TRAIL]
    # Each says which hike it is from, so that its review can be opened
    return [
        {
            **_shown(
                id,
                name,
                (start_of if activity.user_id == viewer_id else day_of)(activity)
                or as_utc(added),
            ),
            "hike": str(activity.id),
        }
        for id, added, _, name, activity in rows
    ]


def hiker_photos(user: User, viewer_id: uuid.UUID, session: Session) -> list[dict]:
    """The photos on one hiker's reviews that this person may see, latest first."""
    rows = session.exec(
        select(ReviewPhoto.id, ReviewPhoto.created_at, Activity)
        # The day of another's hike depends on where its trail is
        .options(selectinload(Activity.canonical_route))
        .join(HikeReview, HikeReview.activity_id == ReviewPhoto.activity_id)
        .join(Activity, Activity.id == HikeReview.activity_id)
        .join(
            UserRouteRating,
            (UserRouteRating.user_id == Activity.user_id)
            & (UserRouteRating.canonical_route_id == Activity.canonical_route_id),
        )
        .where(
            Activity.user_id == user.id,
            Activity.is_ignored.is_(False),
            visible_to(viewer_id),
        )
        .order_by(Activity.start_date.desc().nulls_last(), ReviewPhoto.created_at)
        .limit(MAX_ON_TRAIL)
    ).all()
    result = []
    for id, added, activity in rows:
        # Strava doesn't let apps show its data to anyone but its owner
        hidden = activity.source == SOURCE_STRAVA and user.id != viewer_id
        when = start_of if user.id == viewer_id else day_of
        taken = None if hidden else when(activity)
        shown = _shown(id, user.display_name, taken or as_utc(added))
        result.append({**shown, "hike": str(activity.id)})
    return result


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
