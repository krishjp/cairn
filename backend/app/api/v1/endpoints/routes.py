from fastapi import APIRouter, Depends, HTTPException, Path, Query, Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import aliased
from sqlmodel import Session, and_, case, false, func, not_, or_, select
from app.core.db import get_session
from app.models.models import (
    Bookmark,
    CanonicalRoute,
    TrailPoint,
    TrailSearch,
    User,
    as_utc,
)
from app.api.deps import (
    get_current_user,
    get_optional_user,
)
from app.services.elevation import elevation_of
from app.services import trail_tiles
from app.services.notices import closed_routes
from app.services.places import (
    find_places,
    named_groups,
    passes,
    place_name,
    popular_within,
    towns_named,
)
from app.services.ranking_service import (
    lock_user,
    public_ratings,
    public_ratings_query,
)
from app.services.sections import (
    MAX_NAME_LENGTH,
    SectionError,
    get_or_create_section,
    section_summary,
    line_facts,
    trail_length,
)
from app.services.trail_line import TrailLine, line_of
from app.services.trail_search import (
    has_words,
    is_missing_top,
    is_shown,
    likeness,
    matched_points,
    plain_words,
    point_name,
    popularity,
    telling_phrases,
    typed_words,
    written_apart,
)
from app.services.gpx import GpxError, parse_planned, write_gpx
from app.api.v1.endpoints.activities import GPX_UPLOAD_BODY, GpxUpload, _read_gpx_upload
from geoalchemy2.shape import to_shape
from shapely import wkb, wkt
from functools import lru_cache
from typing import Optional
import logging

router = APIRouter()
logger = logging.getLogger(__name__)

MAX_SEARCH_RESULTS = 50
MAX_IN_VIEW = 30
# Closer in, the map stretches these
MAX_TILE_ZOOM = 14
# The server may already have had it for trail_tiles.KEPT_S
TILE_FRESH_S = 600
# For drawing. Keeps the 207-mile John Muir Trail within 30 m of its real line.
MAX_LINE_POINTS = 1500
# For following a route someone brought: finer than for drawing a known trail
MAX_PLAN_POINTS = 5000
TRAIL_SOURCE = (
    "Trail data © OpenStreetMap contributors, under the ODbL. "
    "It may include U.S. Geological Survey data."
)


# Building a long trail's download takes a moment, and popular ones are asked for again
# and again. Both are kept by what they are made from, so a changed trail is made anew.
@lru_cache(maxsize=128)
def _drawn(shape: bytes) -> list:
    return TrailLine.of(wkb.loads(shape)).simplified(MAX_LINE_POINTS)


@lru_cache(maxsize=32)  # Up to about 1 MB each
def _trail_gpx(name: str, shape: bytes, places: tuple) -> str:
    line = TrailLine.of(wkb.loads(shape))
    marks = [(*line.point_at(at), place, kind) for at, place, kind in places]
    return write_gpx(name, line.vertices.tolist(), marks, TRAIL_SOURCE)


def _shape(geometry) -> bytes:
    """A geometry column's value: the text it was set to, or what was loaded."""
    if isinstance(geometry, str):
        return wkt.loads(geometry).wkb
    return to_shape(geometry).wkb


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
    Search trails and sections by name or alias, then trails by their park or town, or
    by a peak, viewpoint, waterfall or pass along them, which `matched_place` then names.
    The words needn't be exact. Closer matches come first, and trails before sections.
    For the name of a park, a state or a town, the trails there are found too, the most
    popular first.
    """
    asked = q
    q = written_apart(q, session)
    typed = typed_words(q, session)
    if not typed:
        return []
    names, places, points = TrailSearch.names, TrailSearch.places, TrailSearch.points
    # Whole names are between line breaks, and every word between spaces
    phrase = " ".join(plain_words(q))
    is_exact = names.contains(f"\n {phrase} \n")
    is_named = names.contains(phrase)
    # "zion" is the park, more than the trails that have it in their name
    parks, states = named_groups(q, session)
    in_known_place = or_(TrailSearch.area.in_(parks), TrailSearch.region.in_(states))
    # As typed first, or a town written as one word could be taken apart
    towns = towns_named(place_name(asked)) or towns_named(place_name(q))
    nearby = [passes(town.bounds) for town in towns]
    is_near_town = or_(false(), *nearby)
    is_told = [names.contains(each).desc() for each in telling_phrases(q)]
    is_whole = TrailSearch.parent_id.is_(None)
    # Together, so that a state's name also finds the mountain's trails
    of_known_place = and_(is_whole, or_(in_known_place, is_named))
    if not parks and not states:
        of_known_place = false()
    is_alike = has_words([names], typed)
    # "Baldy Bowl" is as good an answer to "mt baldy" as a road to Mount Baldy
    is_worded = and_(*(names.contains(f" {each.word} ") for each in typed))
    # What was typed may name the park or town too, as in "baldy angeles"
    in_place = or_(
        has_words([names, places, points], typed), in_known_place, is_near_town
    )
    is_past_it = points.contains(f"\n {point_name(asked)} \n")
    # Else "Lost World Trail" comes before the trails to the Top of the World
    is_less_named = and_(not_(is_named), is_missing_top(q), is_alike)
    group = case(
        (and_(is_exact, is_whole), 0),
        (of_known_place, 1),
        # These two only if neither its name nor a town is what was typed
        (and_(is_past_it, is_less_named), 5),
        (is_less_named, 6),
        (or_(is_named, is_worded), 2),
        (is_near_town, 3),
        (is_alike, 4),
        (is_past_it, 5),
        else_=7,
    )
    found_by = or_(is_named, is_alike, and_(or_(in_place, is_past_it), is_whole))
    ratings = public_ratings_query().subquery()
    popular = popularity(ratings.c.count)
    ids = session.exec(
        select(TrailSearch.route_id)
        .outerjoin(ratings, ratings.c.route_id == TrailSearch.route_id)
        .where(is_shown(), found_by)
        .order_by(
            group,
            # Trails found by a place, the popular ones first
            case((group.in_([1, 3, 5, 7]), popular), else_=0).desc(),
            TrailSearch.parent_id.is_not(None),
            is_exact.desc(),
            *is_told,
            likeness(names, typed).desc(),
            popular.desc(),
            names,
            TrailSearch.route_id,
        )
        .limit(MAX_SEARCH_RESULTS)
    ).all()
    passed = matched_points(ids, asked, typed, session)
    found = _summaries(_trails(ids, session), session, current_user)
    return [{**trail, "matched_place": passed.get(trail["id"])} for trail in found]


def _trails(ids: list[int], session: Session) -> list:
    """
    (trail, its parent's name, how many sections it has) for each, in this order.
    """
    parent, section = aliased(CanonicalRoute), aliased(CanonicalRoute)
    section_count = (
        select(func.count(section.id))
        .where(section.parent_id == CanonicalRoute.id, section.is_inactive.is_not(True))
        .correlate(CanonicalRoute)
        .scalar_subquery()
    )
    rows = session.exec(
        select(CanonicalRoute, parent.name, section_count)
        .outerjoin(parent, parent.id == CanonicalRoute.parent_id)
        .where(CanonicalRoute.id.in_(ids))
    ).all()
    place = {id: number for number, id in enumerate(ids)}
    return sorted(rows, key=lambda row: place[row[0].id])


def _summaries(rows, session: Session, current_user: Optional[User]) -> list[dict]:
    ratings = {}
    if current_user:
        ratings = public_ratings([r.id for r, _, _ in rows], session)
    closed = closed_routes([r for r, _, _ in rows], session)
    # Where to show it on the map
    lines = {r.id: line_of(r.geometry) for r, _, _ in rows}
    return [
        {
            "id": r.id,
            "name": r.name,
            "area": r.area,
            "region": r.region,
            "start": list(lines[r.id].coords[0][:2]),
            "bounds": list(lines[r.id].bounds),
            "rating": round(ratings[r.id][0], 2) if r.id in ratings else None,
            "is_closed": r.id in closed,
            "length_m": r.length_m,
            **line_facts(r),
            "parent": {"id": r.parent_id, "name": parent_name} if r.parent_id else None,
            "section_count": sections,
        }
        for r, parent_name, sections in rows
    ]


@router.get("/places")
def search_places(q: str, session: Session = Depends(get_session)):
    """Parks, states and towns by name, with the area to show for each."""
    return find_places(q, session)


@router.get("/in-view")
def routes_in_view(
    west: float = Query(ge=-180, le=180),
    south: float = Query(ge=-90, le=90),
    east: float = Query(ge=-180, le=180),
    north: float = Query(ge=-90, le=90),
    session: Session = Depends(get_session),
    current_user: Optional[User] = Depends(get_optional_user),
):
    """The popular trails that start in a part of the map, and how many start there."""
    total, ids = popular_within((west, south, east, north), MAX_IN_VIEW, session)
    trails = _summaries(_trails(ids, session), session, current_user)
    return {"total": total, "trails": trails}


@router.get("/tiles/{z}/{x}/{y}")
def trail_tile(
    z: int = Path(ge=0, le=MAX_TILE_ZOOM),
    x: int = Path(ge=0),
    y: int = Path(ge=0),
    session: Session = Depends(get_session),
):
    """A square of the map with every trail in it, as a gzipped vector tile."""
    if max(x, y) >= 2**z:
        raise HTTPException(status_code=404, detail="There is no such tile")
    return Response(
        trail_tiles.tile(z, x, y, session),
        media_type="application/vnd.mapbox-vector-tile",
        headers={
            "Content-Encoding": "gzip",
            "Cache-Control": f"public, max-age={TILE_FRESH_S}",
        },
    )


@router.get("/credits")
def get_credits(
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user),
):
    """The articles that trail descriptions are taken from, and the trails of each."""
    rows = session.exec(
        select(CanonicalRoute.description_source, CanonicalRoute.name)
        .where(CanonicalRoute.description_source.is_not(None))
        .where(CanonicalRoute.description.is_not(None))
        .order_by(CanonicalRoute.name, CanonicalRoute.id)
    ).all()
    articles: dict[str, list[str]] = {}
    for url, name in rows:
        articles.setdefault(url, []).append(name)
    return [{"url": url, "trails": trails} for url, trails in articles.items()]


@router.post("/plan", openapi_extra=GPX_UPLOAD_BODY)
def read_planned_route(upload: GpxUpload = Depends(_read_gpx_upload)):
    """
    Read a route from a GPX file, to follow on the phone. Nothing is saved here. Its
    line is [longitude, latitude, metres from the start].
    """
    try:
        name, points = parse_planned(upload.data)
    except GpxError as e:
        raise HTTPException(status_code=400, detail=str(e))
    trail = TrailLine(points)
    line = trail.simplified(MAX_PLAN_POINTS, tolerance_m=2)
    name = name or "Imported route"
    return {
        "name": name,
        "length_m": trail.length,
        "line": line,
        "gpx": write_gpx(name, line),
    }


@router.get("/{route_id}/gpx")
def export_trail(
    route_id: int,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user),
):
    """The trail's full line and named places as a GPX file, for other apps."""
    trail = session.get(CanonicalRoute, route_id)
    if not trail:
        raise HTTPException(status_code=404, detail="Trail not found")
    points = session.exec(
        select(TrailPoint)
        .where(TrailPoint.route_id == route_id)
        .order_by(TrailPoint.distance_m, TrailPoint.id)
    ).all()
    places = tuple((p.distance_m, p.name, p.kind) for p in points)
    return Response(
        _trail_gpx(trail.name, _shape(trail.geometry), places),
        media_type="application/gpx+xml",
        headers={"Content-Disposition": f'attachment; filename="trail-{route_id}.gpx"'},
    )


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
        select(CanonicalRoute).where(
            CanonicalRoute.parent_id == route_id,
            CanonicalRoute.is_inactive.is_not(True),
        )
    ).all()
    points = session.exec(
        select(TrailPoint)
        .where(TrailPoint.route_id == route_id)
        .order_by(TrailPoint.distance_m, TrailPoint.id)
    ).all()

    ratings = public_ratings([s.id for s in sections], session)

    def rank(section: CanonicalRoute):
        rating, _ = ratings.get(section.id, (0, 0))
        return (-rating, section.start_m, section.end_m)

    return {
        "trail": {
            "id": trail.id,
            "name": trail.name,
            "length_m": trail_length(trail),
            **line_facts(trail),
        },
        "sections": [section_summary(s, ratings) for s in sorted(sections, key=rank)],
        "points": [
            p.model_dump(include={"id", "name", "kind", "distance_m"}) for p in points
        ],
        "line": _drawn(_shape(trail.geometry)),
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
    return {
        "section": section_summary(section, ratings),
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


def about(route: CanonicalRoute) -> Optional[str]:
    """Its description, unless that only says where it is, as the list already does."""
    text = route.description
    if not text or (text.startswith("In ") and not route.description_source):
        return None
    return text


@router.get("/bookmarks")
def get_bookmarks(
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user),
):
    """The trails the current user bookmarked, the latest first."""
    stmt = (
        select(CanonicalRoute, Bookmark.created_at)
        .join(Bookmark)
        .where(Bookmark.user_id == current_user.id)
        .order_by(Bookmark.created_at.desc(), CanonicalRoute.id)
    )
    results = session.exec(stmt).all()
    ratings = public_ratings([r.id for r, _ in results], session)
    return [
        {
            "id": r.id,
            "name": r.name,
            "rating": round(ratings[r.id][0], 2) if r.id in ratings else None,
            # The park says more than the town does
            "location": ", ".join(p for p in (r.area or r.town, r.region) if p) or None,
            "saved_at": as_utc(saved_at),
            "about": about(r),
            # The same facts as at the top of the trail's page
            "length_m": trail_length(r),
            **line_facts(r),
            "parent": {"id": r.parent_id} if r.parent_id else None,
            "elevation": elevation_of(
                r,
                session.get(CanonicalRoute, r.parent_id) if r.parent_id else None,
                session,
            ),
        }
        for r, saved_at in results
    ]
