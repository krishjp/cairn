"""Hiding trails that few people would hike. See CanonicalRoute.is_inactive."""

from collections import defaultdict
from typing import Dict, Iterator

from geoalchemy2.shape import to_shape
from shapely.geometry import Point
from sqlmodel import Session, or_, select

from app.models.models import (
    Activity,
    Bookmark,
    CanonicalRoute,
    OfficialTrail,
    UserRouteRating,
)
from app.services import osm_files
from app.services.osm_lines import named_trails
from app.services.trail_names import without_via
from app.services.trail_rules import MOST_OF_TRAIL, why_not_a_walk

# Degrees. A trail's own points are in the line of each other way to it, but for rounding
SAME_PLACE = 1e-4


def is_liked(route: CanonicalRoute, session: Session) -> bool:
    """
    Whether somebody hiked, rated or saved a trail or a part of it, or it is known
    elsewhere.
    """
    if route.images or route.article_views or route.description_source:
        return True
    whole_or_part = select(CanonicalRoute.id).where(
        or_(CanonicalRoute.id == route.id, CanonicalRoute.parent_id == route.id)
    )
    return any(
        session.exec(select(column).where(column.in_(whole_or_part)).limit(1)).first()
        for column in (
            Activity.canonical_route_id,
            UserRouteRating.canonical_route_id,
            Bookmark.canonical_route_id,
        )
    )


def may_hide(route: CanonicalRoute, unless_liked: bool, session: Session) -> bool:
    """Not if it is hidden already, or somebody said that it is fine."""
    if route.is_inactive is not None:
        return False
    return not (unless_liked and is_liked(route, session))


def _name(route: CanonicalRoute) -> str:
    """As imports compare names."""
    return without_via(route.map_name or route.name).strip().casefold()


def _other_ways_to(route: CanonicalRoute, copies: list) -> Iterator[CanonicalRoute]:
    """The same trail from other starts, which the map has no entry for."""
    line = to_shape(route.geometry)
    ends = [Point(line.coords[0]), Point(line.coords[-1])]
    for copy in copies:
        other = to_shape(copy.geometry)
        if copy.area != route.area or all(
            other.distance(end) >= SAME_PLACE for end in ends
        ):
            continue
        apart = line.difference(other.buffer(SAME_PLACE)).length
        if apart <= MOST_OF_TRAIL * line.length:
            yield copy


def bikes_and_skis(session: Session) -> list[tuple[CanonicalRoute, str]]:
    """
    The shown trails that an import would hide now, and why, by the downloaded maps. Each
    with the other ways to it.
    """
    shown = session.exec(
        select(CanonicalRoute).where(
            CanonicalRoute.parent_id.is_(None), CanonicalRoute.is_inactive.is_(None)
        )
    ).all()
    official = set(session.exec(select(OfficialTrail.route_id)).all())
    by_id: Dict[int, CanonicalRoute] = {}
    copies: Dict[str, list] = defaultdict(list)
    for route in shown:
        if route.osm_id is not None:
            by_id[route.osm_id] = route
        elif route.id not in official:
            copies[_name(route)].append(route)
    # Only those put together from paths of one name: others were mapped as a hike
    names = {_name(route) for osm_id, route in by_id.items() if osm_id < 0}
    found: Dict[int, tuple[CanonicalRoute, str]] = {}
    walks: set[int] = set()
    for map_file in sorted(osm_files.MAPS.glob(f"*{osm_files.MAP_SUFFIX}")):
        ways, relations = osm_files.paths_named(map_file, names)
        for trail in named_trails(ways, relations):
            why = why_not_a_walk(trail)
            # Its number changes when a path is added that has a lower one
            for way in trail["members"]:
                route = by_id.get(-way["ref"])
                if route and not why:
                    walks.add(route.id)
                elif route and route.id not in found and not is_liked(route, session):
                    found[route.id] = (route, why)
    # Two files each have a part of a trail that crosses a border
    found = {id: hidden for id, hidden in found.items() if id not in walks}
    for route, why in list(found.values()):
        for copy in _other_ways_to(route, copies[_name(route)]):
            if not is_liked(copy, session):
                found[copy.id] = (copy, why)
    return list(found.values())
