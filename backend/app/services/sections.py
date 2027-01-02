"""Sections: named parts of a trail that can be ranked like a trail of their own."""

import uuid
from typing import Optional

import numpy as np
from geoalchemy2.shape import from_shape
from sqlmodel import Session, select

from app.core.config import settings
from app.core.rate_limit import RateLimiter
from app.models.models import CanonicalRoute, ClosureSuggestion, TrailPoint
from app.services.trail_names import without_via
from app.services.trail_line import TrailLine

# What a park closed of a trail until it is asked again: it may be any part
UNKNOWN_PARTS = [[0.0, 1e9]]
MIN_SECTION_M = 400.0
MAX_NAME_LENGTH = 100
# Ends this close count as the same place, or less for short sections.
SAME_END_M = 300.0
SAME_END_SHARE = 0.15
# On long trails, leaving out this much at an end still counts as the whole trail
WHOLE_END_SHARE = 0.01
METERS_PER_MILE = 1609.344
# Junction and guidepost names say less than the place itself, so they need to be
# this much closer to be picked for a name.
VAGUE_KINDS = {"junction", "guidepost"}
VAGUE_PENALTY_M = 150.0


class SectionError(ValueError):
    """The section can't be made; the message is shown to the user."""

    status = 400


class TooManySections(SectionError):
    status = 429


# New sections are public, so one person can't add them without end
new_sections = RateLimiter(limit=20, seconds=60 * 60)


def end_tolerance(length_m: float) -> float:
    return min(SAME_END_M, SAME_END_SHARE * length_m)


def whole_tolerance(length_m: float) -> float:
    return max(end_tolerance(length_m), WHOLE_END_SHARE * length_m)


def covers_whole(start_m: float, end_m: float, length_m: float) -> bool:
    tolerance = whole_tolerance(length_m)
    return start_m <= tolerance and end_m >= length_m - tolerance


def line_facts(route: CanonicalRoute) -> dict:
    """
    What its length needs to be read. `is_one_way` if it ends elsewhere than it starts,
    and then `loop_m`, the length of the loop on it, which nobody walks twice, and
    `loop_start_m`, where along the line that is. One that
    `is_open_loop` is longer than its length, by a part that isn't mapped.
    """
    is_whole = route.parent_id is None
    line = TrailLine.of(route.geometry, name=route.name if is_whole else "")
    loop = line.inner_loop if is_whole else None
    return {
        "is_one_way": line.is_one_way,
        "loop_m": loop and loop[1] - loop[0],
        "loop_start_m": loop and loop[0],
        "is_open_loop": line.is_open_loop,
        "shape": line.shape,
        "bike_in_m": route.bike_in_m,
    }


def trail_length(route: CanonicalRoute) -> float:
    if route.length_m is None:
        route.length_m = TrailLine.of(route.geometry).length
    return route.length_m


def find_section(
    trail_id: int, start_m: float, end_m: float, session: Session
) -> Optional[CanonicalRoute]:
    """The existing section that is nearly the same as this one, if any."""
    sections = session.exec(
        select(CanonicalRoute).where(
            CanonicalRoute.parent_id == trail_id,
            CanonicalRoute.start_m.between(start_m - SAME_END_M, start_m + SAME_END_M),
            CanonicalRoute.end_m.between(end_m - SAME_END_M, end_m + SAME_END_M),
        )
    ).all()

    def difference(section: CanonicalRoute) -> float:
        return max(abs(section.start_m - start_m), abs(section.end_m - end_m))

    same = [
        s
        for s in sections
        if difference(s) <= end_tolerance(min(end_m - start_m, s.end_m - s.start_m))
    ]
    return min(same, key=lambda s: (difference(s), s.id), default=None)


def default_name(
    trail: CanonicalRoute, start_m: float, end_m: float, session: Session
) -> str:
    points = session.exec(
        select(TrailPoint).where(TrailPoint.route_id == trail.id)
    ).all()
    tolerance = end_tolerance(end_m - start_m)

    def nearest(position: float) -> Optional[str]:
        def cost(point: TrailPoint) -> float:
            away = abs(point.distance_m - position)
            return away + (VAGUE_PENALTY_M if point.kind in VAGUE_KINDS else 0)

        near = [p for p in points if abs(p.distance_m - position) <= tolerance]
        return min(near, key=cost).name if near else None

    start, end = nearest(start_m), nearest(end_m)
    start_mile, end_mile = (f"{m / METERS_PER_MILE:.1f}" for m in (start_m, end_m))
    if start == end:  # Neither end has a name, or both have the same one
        return f"{without_via(trail.name)}, mile {start_mile} to {end_mile}"
    return f"{start or f'Mile {start_mile}'} to {end or f'mile {end_mile}'}"


def get_or_create_section(
    trail_id: int,
    start_m: float,
    end_m: float,
    name: Optional[str],
    session: Session,
    creator: Optional[uuid.UUID] = None,
) -> tuple[CanonicalRoute, bool]:
    """
    The section and whether it is new. Raises SectionError if it can't exist.
    Leaves the transaction open, holding a lock on the trail: the caller commits.
    """
    # The lock makes a second person asking for the same section wait, then find it.
    # It also keeps an import from changing the trail's shape meanwhile.
    trail = session.exec(
        select(CanonicalRoute)
        .where(CanonicalRoute.id == trail_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).one()
    if trail.parent_id is not None:
        raise SectionError(
            "This is already a section. Pick a section of the whole trail."
        )

    line = TrailLine.of(trail.geometry)
    start_m, end_m = sorted((start_m, end_m))
    # Allow for the caller having rounded the trail's length
    if start_m < 0 or end_m > line.length + 1:
        raise SectionError("That section goes past the end of the trail.")
    end_m = min(end_m, line.length)
    if covers_whole(start_m, end_m, line.length):
        raise SectionError(
            f"That's nearly all of {trail.name}. Log the whole trail instead."
        )
    if end_m - start_m < MIN_SECTION_M:
        raise SectionError(
            f"A section has to be at least {MIN_SECTION_M / METERS_PER_MILE:.2f} miles "
            f"({MIN_SECTION_M:.0f} metres) long."
        )

    existing = find_section(trail.id, start_m, end_m, session)
    if existing:
        return existing, False
    if creator and not new_sections.allow(creator):
        raise TooManySections(
            "You've added a lot of sections. Please try again in an hour."
        )

    section = CanonicalRoute(
        name=(name or "").strip() or default_name(trail, start_m, end_m, session),
        geometry=from_shape(line.slice(start_m, end_m), srid=4326),
        length_m=end_m - start_m,
        area=trail.area,
        parent_id=trail.id,
        start_m=start_m,
        end_m=end_m,
        rating_mu=5.0,
        rating_sigma=settings.RANKING_INITIAL_SIGMA,
        rating_score=5.0,
    )
    session.add(section)
    session.flush()
    return section, True


def section_summary(section: CanonicalRoute, ratings: dict) -> dict:
    rating, count = ratings.get(section.id, (None, 0))
    return {
        "id": section.id,
        "name": section.name,
        "start_m": section.start_m,
        "end_m": section.end_m,
        "length_m": section.length_m,
        **line_facts(section),
        "rating": round(rating, 2) if rating is not None else None,
        "rating_count": count,
    }


def forget_closed_parts(trail: CanonicalRoute, session: Session) -> None:
    """
    For a trail whose line changes: which parts a park closed is measured from the old
    start. Until the park is asked again, a notice about them is shown on every section,
    and an admin isn't offered the old miles.
    """
    rows = select(ClosureSuggestion).where(ClosureSuggestion.route_id == trail.id)
    for row in session.exec(rows.with_for_update()).all():
        row.parts = UNKNOWN_PARTS
        if row.status == "pending" and row.kind == "caution":
            row.text = "Part of this trail is closed. See the park's page for which."
            row.version += 1


def move_sections(
    trail: CanonicalRoute, new_line: TrailLine, max_away_m: float, session: Session
) -> bool:
    """
    Keep a trail's sections in the same places on the ground when its line changes.
    If any section's ends aren't on the new line, changes nothing and returns False.
    """
    sections = session.exec(
        select(CanonicalRoute).where(CanonicalRoute.parent_id == trail.id)
    ).all()
    moves = []
    for section in sections:
        old = TrailLine.of(section.geometry)
        starts = new_line.locate_all(*old.points[0], max_away_m)
        ends = new_line.locate_all(*old.points[-1], max_away_m)
        # A line can pass one place twice, so take the pair that keeps the length.
        pairs = [
            (abs(abs(a - b) - old.length), min(a, b), max(a, b))
            for a in starts
            for b in ends
        ]
        if not pairs:
            return False
        change, start_m, end_m = min(pairs)
        if change > max(500.0, 0.5 * old.length) or end_m <= start_m:
            return False
        moves.append((section, start_m, end_m))

    if not np.array_equal(TrailLine.of(trail.geometry).points, new_line.points):
        forget_closed_parts(trail, session)
    for section, start_m, end_m in moves:
        section.start_m, section.end_m = start_m, end_m
        section.length_m = end_m - start_m
        section.geometry = from_shape(new_line.slice(start_m, end_m), srid=4326)
        session.add(section)
    return True


def move_points(
    trail: CanonicalRoute,
    old: TrailLine,
    new: TrailLine,
    max_away_m: float,
    session: Session,
) -> None:
    """
    Keep a trail's named places where they are on the ground when its line changes. Those
    that are only on the old line go.
    """
    points = select(TrailPoint).where(TrailPoint.route_id == trail.id)
    for point in session.exec(points).all():
        point.distance_m, away = new.locate(*old.point_at(point.distance_m))
        if away > max_away_m:
            session.delete(point)
