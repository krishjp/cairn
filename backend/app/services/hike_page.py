"""A hike's own page: who, when, their review, and a map of it."""

import uuid

import numpy as np
from geoalchemy2 import Geography, Geometry
from geoalchemy2.shape import to_shape
from sqlalchemy import and_, cast, func, or_
from sqlalchemy.orm import aliased
from sqlmodel import Session, select

from app.models.models import (
    SOURCE_STRAVA,
    Activity,
    CanonicalRoute,
    HikeReview,
    User,
    UserRouteRating,
    activity_fields,
    as_utc,
    hiked_on_trail,
    day_of,
    start_of,
)
from app.services.matching import near_line
from app.services.ranking_service import can_see_scores, is_live, visible_to
from app.services.recordings import off_trail_fields
from app.services.review_photos import JOINS_WITHIN_M, photos_of
from app.services.reviews import reviews_of
from app.services.trail_line import TrailLine

# A track is shown from where it first comes this close (JOINS_WITHIN_M) to the trail
# to where it last does. What comes before and after could lead to someone's home or car.
# Between those, side trips are shown up to this far from the trail
STRAYS_WITHIN_M = 100.0
MAX_POINTS = 1500
# Finer than a trail's line, to keep what a recording shows close up
KEEP_WITHIN_M = 1.0


def _visible_hikes(viewer_id: uuid.UUID):
    """
    Selects the hikes this person may open, whether they may see where, when and how
    long it was, and the recording it came from.
    """
    recording = aliased(Activity)
    is_mine = Activity.user_id == viewer_id
    is_ranked = UserRouteRating.user_id.is_not(None)
    # Strava doesn't let apps show its data to anyone but its owner
    has_details = or_(is_mine, recording.source != SOURCE_STRAVA)
    # The map is only the part by the trail, which a recording may not have. For a long
    # one that has none, ST_DWithin compares every pair of points, which takes minutes.
    by_trail = func.ST_Buffer(cast(CanonicalRoute.geometry, Geography), JOINS_WITHIN_M)
    has_map = and_(
        has_details,
        func.coalesce(
            func.ST_Intersects(recording.raw_polyline, cast(by_trail, Geometry)), False
        ),
    )
    hikes = (
        select(Activity, User, UserRouteRating, recording, has_details)
        .join(User, User.id == Activity.user_id)
        .join(CanonicalRoute, CanonicalRoute.id == Activity.canonical_route_id)
        .join(
            recording, recording.id == func.coalesce(Activity.part_of_id, Activity.id)
        )
        .outerjoin(
            UserRouteRating,
            (UserRouteRating.user_id == Activity.user_id)
            & (UserRouteRating.canonical_route_id == Activity.canonical_route_id)
            & is_live(),
        )
        .where(
            Activity.is_ignored.is_(False),
            Activity.canonical_route_id.is_not(None),
            or_(is_mine, is_ranked & visible_to(viewer_id)),
        )
    )
    return hikes, has_map


# What others get of a hike in lists. Its own name can say where someone lives, and its
# Strava id leads to the rest.
SHOWN_TO_OTHERS = (
    "id",
    "user_id",
    "canonical_route_id",
    "start_date",
    "distance",
    "moving_time",
    "elapsed_time",
)


def hikes_for(viewer: User, activities: list[Activity], session: Session) -> list[dict]:
    """
    Hikes this person may see, as lists send them. Of other people's, only what the
    hike's own page shows as well.
    """
    parents = {a.part_of_id for a in activities if a.part_of_id}
    from_strava = set(
        session.exec(
            select(Activity.id).where(
                Activity.id.in_(parents), Activity.source == SOURCE_STRAVA
            )
        ).all()
    )
    result = []
    for activity in activities:
        fields = {**activity_fields(activity), **hiked_on_trail(activity)}
        if activity.user_id != viewer.id:
            if activity.source == SOURCE_STRAVA or activity.part_of_id in from_strava:
                fields.update(
                    start_date=None,
                    distance=None,
                    moving_time=None,
                    elapsed_time=None,
                )
            fields = {k: fields[k] for k in SHOWN_TO_OTHERS}
            if fields["start_date"]:
                fields["start_date"] = day_of(activity)
        result.append(fields)
    return result


def reviewed_hikes(
    route_id: int, user_ids: set[uuid.UUID], viewer_id: uuid.UUID, session: Session
) -> dict[uuid.UUID, tuple[uuid.UUID, bool]]:
    """
    The hike to open from each of these people's review of a trail, by their id: the
    latest with a map if there is one, else the latest. And whether it has a map this
    person may see.
    """
    hikes, has_map = _visible_hikes(viewer_id)
    found = session.exec(
        hikes.where(
            Activity.canonical_route_id == route_id, Activity.user_id.in_(user_ids)
        )
        .with_only_columns(Activity.user_id, Activity.id, has_map)
        .distinct(Activity.user_id)
        .order_by(
            Activity.user_id, has_map.desc(), Activity.start_date.desc().nulls_last()
        )
    ).all()
    return {user_id: (hike_id, shows_map) for user_id, hike_id, shows_map in found}


def maps_of(activity_ids: list, viewer_id: uuid.UUID, session: Session) -> dict:
    """Whether each of these hikes has a map this person may see, by its id."""
    hikes, has_map = _visible_hikes(viewer_id)
    found = hikes.where(Activity.id.in_(activity_ids)).with_only_columns(
        Activity.id, has_map
    )
    return dict(session.exec(found).all())


def describe_hike(activity_id: uuid.UUID, viewer: User, session: Session):
    """
    A hike's own page, or None if this person may not see it. Its line is [longitude,
    latitude, metres hiked], where the metres don't go up across a part left out.
    """
    hikes, _ = _visible_hikes(viewer.id)
    found = session.exec(hikes.where(Activity.id == activity_id)).first()
    if not found:
        return None
    activity, hiker, rating, recording, has_details = found
    trail = session.get(CanonicalRoute, activity.canonical_route_id)
    details = dict.fromkeys(("start_date", "distance", "moving_time", "elapsed_time"))
    details["line"] = []
    if has_details:
        when = start_of if hiker.id == viewer.id else day_of
        details = {**hiked_on_trail(activity), "start_date": when(activity)}
        details["line"] = (
            _on_trail(recording, TrailLine.of(trail.geometry))
            if recording.raw_polyline is not None
            else []
        )
    # This hike's own review. A ranking with none at all, as when the hike it was
    # written on moved away, stands for any of its hikes
    written = reviews_of(hiker.id, trail.id, session) if rating else []
    review = session.get(HikeReview, activity.id) if rating else None
    text = score = reviewed_at = None
    if review:
        text, reviewed_at = review.public_comment, review.reviewed_at
        score = rating.rating_score
    elif rating and not written:
        text, reviewed_at = rating.public_comment, rating.last_ranked_at
        score = rating.rating_score
    show_score = rating and (hiker.id != viewer.id or can_see_scores(viewer, session))
    return {
        "id": activity.id,
        "trail": {"id": trail.id, "name": trail.name},
        "hiker": hiker.display_name,
        "hiker_id": hiker.id,
        "is_mine": hiker.id == viewer.id,
        "is_ranked": rating is not None,
        "is_private": bool(rating and rating.is_private),
        "is_reviewed": review is not None,
        "rating": round(score, 2) if show_score and score is not None else None,
        "trail_rating": round(rating.rating_score, 2) if show_score else None,
        "review": (text or "").strip() or None,
        # Only its hiker is asked about it
        "off_trail": off_trail_fields(activity, session)
        if hiker.id == viewer.id
        else None,
        "reviewed_at": as_utc(reviewed_at) if reviewed_at else None,
        "photos": photos_of(
            activity.id, hiker.display_name, details["start_date"], session
        )
        if rating
        else [],
        **details,
    }


def _on_trail(recording: Activity, trail: TrailLine) -> list:
    shape = to_shape(recording.raw_polyline)
    if shape.is_empty:
        return []
    points = np.asarray(shape.coords)[:, :2]
    joins = np.flatnonzero(near_line(points, trail, JOINS_WITHIN_M))
    if not len(joins):
        return []
    shown = near_line(points, trail, STRAYS_WITHIN_M)
    shown[: joins[0]] = False
    shown[joins[-1] + 1 :] = False

    # Pieces end where the track strays, and where the recording has a gap
    cuts = np.flatnonzero(np.diff(shown)) + 1
    cuts = np.union1d(cuts, recording.track_breaks or []).astype(int)
    pieces = [
        TrailLine(piece)
        for piece, is_shown in zip(np.split(points, cuts), np.split(shown, cuts))
        if len(piece) > 1 and is_shown[0]
    ]
    line, hiked = [], 0.0
    for piece in pieces:
        line += [
            (lon, lat, round(hiked + at, 1))
            for lon, lat, at in piece.simplified(
                max(MAX_POINTS // len(pieces), 20), KEEP_WITHIN_M
            )
        ]
        hiked = line[-1][2]
    return line
