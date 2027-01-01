"""Exporting and deleting everything that belongs to one person."""

import base64
from datetime import datetime, timezone

from geoalchemy2.shape import to_shape
from shapely.geometry import mapping
from sqlmodel import Session, delete, or_, select, update

from app.models.models import (
    UserAvatar,
    Activity,
    AppleToken,
    AuthIdentity,
    Block,
    Bookmark,
    CanonicalRoute,
    Comparison,
    DataExport,
    EmailLogin,
    Follow,
    HikeReview,
    Report,
    ReviewPhoto,
    RouteProposal,
    StravaAccount,
    User,
    UserRouteRating,
    activity_fields,
    as_utc,
)
from app.services.accounts import EMAIL_PROVIDER, own_profile
from app.services.proposals import proposal_fields
from app.services.ranking_service import lock_user

# Every column that points at a user. A test fails if the database has one more.
OWNED = (
    Report.reporter_id,
    Report.reported_id,
    Block.blocker_id,
    Block.blocked_id,
    UserRouteRating.user_id,
    Comparison.user_id,
    Bookmark.user_id,
    Activity.user_id,  # Their suggestions and named routes go with them
    Follow.follower_id,
    Follow.followed_id,
    StravaAccount.user_id,
    AuthIdentity.user_id,
    AppleToken.user_id,  # Let go of first, see below
    UserAvatar.user_id,
    DataExport.user_id,  # Not in the download itself
)


def delete_account(user: User, session: Session) -> None:
    """All in one transaction. Trails and sections have no owner, so they stay."""
    lock_user(user, session)  # Also holds back anything being added for them
    emails = session.exec(
        select(AuthIdentity.subject).where(
            AuthIdentity.user_id == user.id, AuthIdentity.provider == EMAIL_PROVIDER
        )
    ).all()
    # Blanked, not deleted, so that the limits per network address still count them
    session.exec(
        update(EmailLogin)
        .where(EmailLogin.email.in_(emails))
        .values(email="", used_at=datetime.utcnow())
    )
    # Kept without an owner until Apple has been told, see revoke_apple_tokens
    session.exec(
        update(AppleToken)
        .where(AppleToken.user_id == user.id)
        .values(user_id=None, subject=None)
    )
    for column in OWNED:
        session.exec(delete(column.class_).where(column == user.id))
    session.exec(delete(User).where(User.id == user.id))
    session.commit()


def _geojson(activity: Activity):
    """The track, in separate lines where the recording stopped and started."""
    if activity.raw_polyline is None:
        return None
    line = to_shape(activity.raw_polyline)
    if not activity.track_breaks:
        return mapping(line)
    coords = list(line.coords)
    ends = [0, *activity.track_breaks, len(coords)]
    return {
        "type": "MultiLineString",
        "coordinates": [coords[a:b] for a, b in zip(ends, ends[1:])],
    }


def _picture(data: bytes) -> str:
    """A stored JPEG, put in the download itself: a link to it would stop working."""
    return f"data:image/jpeg;base64,{base64.b64encode(data).decode()}"


def _photos(activity_id, session: Session) -> list[dict]:
    rows = session.exec(
        select(ReviewPhoto)
        .where(ReviewPhoto.activity_id == activity_id)
        .order_by(ReviewPhoto.created_at, ReviewPhoto.id)
    ).all()
    return [
        {
            "image": _picture(p.data),
            "location": None if p.lon is None else [p.lon, p.lat],
            "added_at": as_utc(p.created_at),
        }
        for p in rows
    ]


def export_account(user: User, session: Session) -> dict:
    """The person's own data. Of other people, only the names they already see."""
    names = dict(
        session.exec(
            select(CanonicalRoute.id, CanonicalRoute.name).where(
                CanonicalRoute.id.in_(
                    select(Activity.canonical_route_id)
                    .where(Activity.user_id == user.id)
                    .union(
                        select(UserRouteRating.canonical_route_id).where(
                            UserRouteRating.user_id == user.id
                        ),
                        select(Bookmark.canonical_route_id).where(
                            Bookmark.user_id == user.id
                        ),
                        select(Comparison.winner_route_id).where(
                            Comparison.user_id == user.id
                        ),
                        select(Comparison.loser_route_id).where(
                            Comparison.user_id == user.id
                        ),
                    )
                )
            )
        ).all()
    )

    def rows(model):
        return session.exec(select(model).where(model.user_id == user.id)).all()

    def trail(route_id):
        return {"route_id": route_id, "trail_name": names.get(route_id)}

    proposals = {
        p.activity_id: proposal_fields(p)
        for p in session.exec(
            select(RouteProposal)
            .join(Activity, Activity.id == RouteProposal.activity_id)
            .where(Activity.user_id == user.id)
        ).all()
    }
    hikes = [
        {
            **activity_fields(a),
            "named_route": proposals.get(a.id),
            "trail_name": names.get(a.canonical_route_id),
            "track": _geojson(a),
            "photos": _photos(a.id, session),
        }
        for a in rows(Activity)
    ]
    follows = session.exec(
        select(Follow, User)
        .join(
            User,
            or_(User.id == Follow.follower_id, User.id == Follow.followed_id)
            & (User.id != user.id),
        )
        .where(or_(Follow.follower_id == user.id, Follow.followed_id == user.id))
    ).all()
    avatar = session.get(UserAvatar, user.id)
    return {
        "exported_at": datetime.now(timezone.utc),
        "profile": {
            **own_profile(user, session),
            "avatar": _picture(avatar.data) if avatar else None,
        },
        "hikes": hikes,
        "ratings": [
            {
                **trail(r.canonical_route_id),
                "score": r.rating_score,
                "public_comment": r.public_comment,
                "is_private": r.is_private,
                "last_ranked_at": as_utc(r.last_ranked_at),
            }
            for r in rows(UserRouteRating)
        ],
        "reviews": [
            {
                "activity_id": r.activity_id,
                "score": r.score,
                "public_comment": r.public_comment,
                "reviewed_at": as_utc(r.reviewed_at),
            }
            for r in session.exec(
                select(HikeReview)
                .join(Activity, Activity.id == HikeReview.activity_id)
                .where(Activity.user_id == user.id)
                .order_by(HikeReview.reviewed_at)
            ).all()
        ],
        "comparisons": [
            {
                "winner": trail(c.winner_route_id),
                "loser": trail(c.loser_route_id),
                "at": as_utc(c.timestamp),
            }
            for c in rows(Comparison)
        ],
        "follows": [
            {
                "direction": "following" if f.follower_id == user.id else "follower",
                "username": other.username,
                "display_name": other.display_name,
                "status": f.status,
                "since": as_utc(f.created_at),
            }
            for f, other in follows
        ],
        "blocked": [
            {"username": u.username, "since": as_utc(b.created_at)}
            for b, u in session.exec(
                select(Block, User)
                .join(User, User.id == Block.blocked_id)
                .where(Block.blocker_id == user.id)
            ).all()
        ],
        "reports": [
            {
                "reason": r.reason,
                "activity_id": r.activity_id,
                "at": as_utc(r.created_at),
            }
            for r in session.exec(
                select(Report).where(Report.reporter_id == user.id)
            ).all()
        ],
        "bookmarks": [
            {**trail(b.canonical_route_id), "saved_at": as_utc(b.created_at)}
            for b in rows(Bookmark)
        ],
    }
