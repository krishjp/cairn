"""Makes a trail we already have start at its other end, without moving anything on it."""

import re
from typing import Optional

from geoalchemy2.shape import from_shape, to_shape
from sqlmodel import Session, select

from app.models.models import (
    CanonicalRoute,
    SectionSuggestion,
    TrailElevation,
    TrailNotice,
    TrailPoint,
)
from app.services.elevation import turned_elevation
from app.services.sections import default_name, forget_closed_parts
from app.services.trail_line import TrailLine

# Words that count from the start, which can't be turned round with the line
MILE_MARKER = re.compile(r"\bmiles? \d", re.IGNORECASE)


def made_up_names(trail: CanonicalRoute, session: Session) -> Optional[list]:
    """
    A trail's sections whose names we made up from where they are, or None if somebody
    wrote a mile marker in another section's name or in a notice that wasn't ended.
    """
    sections = session.exec(
        select(CanonicalRoute).where(CanonicalRoute.parent_id == trail.id)
    ).all()
    ours = [
        s
        for s in sections
        if s.name == default_name(trail, s.start_m, s.end_m, session)
    ]
    ids = [trail.id, *(section.id for section in sections)]
    notices = select(TrailNotice.text).where(
        TrailNotice.route_id.in_(ids), TrailNotice.ended_at.is_(None)
    )
    written = [section.name for section in sections if section not in ours]
    if any(MILE_MARKER.search(text) for text in [*written, *session.exec(notices)]):
        return None
    return ours


def turn_round(trail: CanonicalRoute, session: Session) -> bool:
    """
    Reverses the line of a trail, and measures its sections, places, suggestions and
    heights from the new start. Changes nothing and returns False if somebody wrote a
    mile marker in a section's name or a notice. The trail must be locked.
    """
    sections = session.exec(
        select(CanonicalRoute).where(CanonicalRoute.parent_id == trail.id)
    ).all()
    # These are made again, since they say where the section starts
    ours = made_up_names(trail, session)
    if ours is None:
        return False

    forget_closed_parts(trail, session)
    line = to_shape(trail.geometry)
    old, new = TrailLine.of(line), TrailLine.of(line.reverse())

    def from_new_start(part) -> tuple[float, float]:
        return (
            max(old.length - part.end_m, 0.0),
            min(old.length - part.start_m, new.length),
        )

    for point in session.exec(
        select(TrailPoint).where(TrailPoint.route_id == trail.id)
    ).all():
        point.distance_m = max(old.length - point.distance_m, 0.0)
    for suggestion in session.exec(
        select(SectionSuggestion).where(SectionSuggestion.route_id == trail.id)
    ).all():
        suggestion.start_m, suggestion.end_m = from_new_start(suggestion)
    elevation = session.get(TrailElevation, trail.id, populate_existing=True)
    if elevation:
        for field, value in turned_elevation(elevation, old, new).items():
            setattr(elevation, field, value)
    trail.geometry = from_shape(line.reverse(), srid=4326)
    session.flush()
    for section in sections:
        section.start_m, section.end_m = from_new_start(section)
        part = new.slice(section.start_m, section.end_m)
        section.geometry = from_shape(part, srid=4326)
        if section in ours:
            section.name = default_name(trail, section.start_m, section.end_m, session)
    session.flush()
    return True
