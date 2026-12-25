from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import aliased
from sqlmodel import Session, and_, func, or_, select
from app.core.db import get_session
from app.core.config import settings
from app.models.models import Activity, Bookmark, CanonicalRoute, TrailPoint, User
from app.api.deps import (
    get_current_admin_user,
    get_current_user,
    get_optional_user,
)
from app.services.geometry import trim_linestring_by_meters, simplify_geometry
from app.services.notices import closed_routes
from app.services.ranking_service import can_see_scores, lock_user, public_ratings
from app.services.sections import (
    MAX_NAME_LENGTH,
    SectionError,
    get_or_create_section,
    section_summary,
    is_one_way,
    trail_length,
)
from app.services.trail_line import TrailLine
from geoalchemy2.shape import to_shape, from_shape
from typing import Optional
import uuid
import logging

router = APIRouter()
logger = logging.getLogger(__name__)

MAX_SEARCH_RESULTS = 50
# For drawing. Keeps the 207-mile John Muir Trail within 30 m of its real line.
MAX_LINE_POINTS = 1500


class NewSection(BaseModel):
    start_m: float = Field(allow_inf_nan=False)
    end_m: float = Field(allow_inf_nan=False)
    name: Optional[str] = Field(default=None, max_length=MAX_NAME_LENGTH)


@router.get("/search")
def search_routes(
    q: str,
    session: Session = Depends(get_session),
    current_user: Optional[User] = Depends(get_optional_user),
):
    """
    Search trails and sections by name or alias, then trails by the park they are in.
    Trails come before sections.
    """
    q = q.strip()
    parent, section = aliased(CanonicalRoute), aliased(CanonicalRoute)
    section_count = (
        select(func.count(section.id))
        .where(section.parent_id == CanonicalRoute.id)
        .correlate(CanonicalRoute)
        .scalar_subquery()
    )
    # Aliases are one per line
    names = func.concat("\n", CanonicalRoute.name, "\n", CanonicalRoute.aliases, "\n")
    is_exact = names.icontains(f"\n{q}\n", autoescape=True)
    is_named = names.icontains(q, autoescape=True)
    in_park = CanonicalRoute.area.icontains(q, autoescape=True)
    stmt = (
        select(CanonicalRoute, parent.name, section_count)
        .outerjoin(parent, parent.id == CanonicalRoute.parent_id)
        .where(or_(is_named, and_(in_park, CanonicalRoute.parent_id.is_(None))))
        .order_by(
            is_named.desc(),
            CanonicalRoute.parent_id.is_not(None),
            is_exact.desc(),
            CanonicalRoute.name,
            CanonicalRoute.id,
        )
        .limit(MAX_SEARCH_RESULTS)
    )
    rows = session.exec(stmt).all()
    ratings = {}
    if current_user and can_see_scores(current_user, session):
        ratings = public_ratings([r.id for r, _, _ in rows], session)
    closed = closed_routes([r for r, _, _ in rows], session)
    return [
        {
            "id": r.id,
            "name": r.name,
            "area": r.area,
            "rating": round(ratings[r.id][0], 2) if r.id in ratings else None,
            "is_closed": r.id in closed,
            "length_m": r.length_m,
            "is_one_way": is_one_way(r),
            "parent": {"id": r.parent_id, "name": parent_name} if r.parent_id else None,
            "section_count": sections,
        }
        for r, parent_name, sections in rows
    ]


@router.get("/{route_id}/sections")
def get_sections(
    route_id: int,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user),
):
    """
    A trail's sections, best rated first, the named places along it, and its line as
    [longitude, latitude, metres from the start].
    """
    trail = session.get(CanonicalRoute, route_id)
    if not trail:
        raise HTTPException(status_code=404, detail="Trail not found")
    sections = session.exec(
        select(CanonicalRoute).where(CanonicalRoute.parent_id == route_id)
    ).all()
    points = session.exec(
        select(TrailPoint)
        .where(TrailPoint.route_id == route_id)
        .order_by(TrailPoint.distance_m, TrailPoint.id)
    ).all()

    ratings = public_ratings([s.id for s in sections], session)
    show_scores = can_see_scores(current_user, session)

    def rank(section: CanonicalRoute):
        # The order would give the scores away, so it is by position until they show
        rating, _ = ratings.get(section.id, (0, 0))
        return (-rating if show_scores else 0, section.start_m, section.end_m)

    return {
        "trail": {
            "id": trail.id,
            "name": trail.name,
            "length_m": trail_length(trail),
            "is_one_way": is_one_way(trail),
        },
        "sections": [
            section_summary(s, ratings, show_scores) for s in sorted(sections, key=rank)
        ],
        "points": [
            p.model_dump(include={"id", "name", "kind", "distance_m"}) for p in points
        ],
        "line": TrailLine.of(trail.geometry).simplified(MAX_LINE_POINTS),
    }


@router.post("/{route_id}/sections")
def create_section(
    route_id: int,
    new: NewSection,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user),
):
    """Add a section, or get the existing one if it is nearly the same."""
    if not session.get(CanonicalRoute, route_id):
        raise HTTPException(status_code=404, detail="Trail not found")
    try:
        section, created = get_or_create_section(
            route_id,
            new.start_m,
            new.end_m,
            new.name,
            session,
            creator=current_user.id,
        )
    except SectionError as e:
        raise HTTPException(status_code=e.status, detail=str(e))
    session.commit()
    session.refresh(section)
    ratings = public_ratings([section.id], session)
    show_scores = can_see_scores(current_user, session)
    return {
        "section": section_summary(section, ratings, show_scores),
        "created": created,
    }


@router.post("/bookmark/{route_id}")
def toggle_bookmark(
    route_id: int,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user),
):
    """Toggle a bookmark for a trail."""
    if not session.get(CanonicalRoute, route_id):
        raise HTTPException(status_code=404, detail="Trail not found")
    lock_user(current_user, session)  # So that a double tap takes turns
    stmt = select(Bookmark).where(
        Bookmark.user_id == current_user.id, Bookmark.canonical_route_id == route_id
    )
    existing = session.exec(stmt).first()

    if existing:
        session.delete(existing)
        session.commit()
        return {"status": "unbookmarked"}
    else:
        new_bookmark = Bookmark(user_id=current_user.id, canonical_route_id=route_id)
        session.add(new_bookmark)
        session.commit()
        return {"status": "bookmarked"}


@router.get("/bookmarks")
def get_bookmarks(
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user),
):
    """List all bookmarked trails for the current user."""
    stmt = (
        select(CanonicalRoute).join(Bookmark).where(Bookmark.user_id == current_user.id)
    )
    results = session.exec(stmt).all()
    ratings = {}
    if can_see_scores(current_user, session):
        ratings = public_ratings([r.id for r in results], session)
    return [
        {
            "id": r.id,
            "name": r.name,
            "rating": round(ratings[r.id][0], 2) if r.id in ratings else None,
        }
        for r in results
    ]


@router.post("/promote-activity/{activity_id}")
def promote_activity(
    activity_id: uuid.UUID,
    name: str,
    trim_start_m: float = 50.0,
    trim_end_m: float = 50.0,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_admin_user),
):
    """
    Promotes a user activity to a new Canonical Route.
    Trims the start and end of the activity to clean up trailhead noise.
    """
    # Fetch activity
    activity = session.get(Activity, activity_id)
    if not activity:
        raise HTTPException(status_code=404, detail="Activity not found.")

    if activity.user_id != current_user.id:
        raise HTTPException(status_code=403, detail="You do not own this activity.")

    if activity.raw_polyline is None:
        raise HTTPException(
            status_code=400,
            detail="This hike was logged without a track, so it can't become a trail.",
        )

    if activity.track_breaks:
        raise HTTPException(
            status_code=400,
            detail="This recording has gaps, so it can't become a trail.",
        )

    try:
        # Convert to Shapely and Clean
        # activity.raw_polyline is a WKBElement
        shape = to_shape(activity.raw_polyline)

        # Trim
        cleaned_shape = trim_linestring_by_meters(shape, trim_start_m, trim_end_m)

        # Simplify (Douglas-Peucker)
        final_shape = simplify_geometry(cleaned_shape)

        # Create Canonical Route
        new_route = CanonicalRoute(
            name=name,
            geometry=from_shape(final_shape, srid=4326),
            length_m=TrailLine.of(final_shape).length,
            rating_mu=5.0,
            rating_sigma=settings.RANKING_INITIAL_SIGMA,
            rating_score=5.0,
        )

        session.add(new_route)
        session.commit()
        session.refresh(new_route)

        # Link activity to the new route
        activity.canonical_route_id = new_route.id
        activity.match_confidence = 1.0  # 100% match since it DEFINES the route
        session.add(activity)
        session.commit()

        logger.info(
            f"Activity {activity_id} promoted to new route: {name} (ID: {new_route.id})"
        )
        return {"status": "success", "route_id": new_route.id, "name": new_route.name}

    except Exception as e:
        logger.error(f"Error promoting activity: {e}")
        raise HTTPException(status_code=500, detail="Promotion failed.")
