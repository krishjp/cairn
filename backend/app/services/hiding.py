"""Hiding trails that few people would hike. See CanonicalRoute.is_inactive."""

from collections import defaultdict
from typing import Dict, Iterator

from geoalchemy2.shape import to_shape
from shapely.geometry import Point
from sqlmodel import Session, exists, select

from app.models.models import Activity, Bookmark, CanonicalRoute, UserRouteRating
from app.services import osm_files
from app.services.trail_rules import without_via, why_not_a_walk

# Degrees. A trail's own points are in the line of each other way to it, but for rounding
SAME_PLACE = 1e-4
# Degrees around a trail in which ways of its name are parts of it
AROUND = 0.002


def is_liked(route: CanonicalRoute, session: Session) -> bool:
    """Whether somebody hiked, rated or saved a trail, or it is known elsewhere."""
    if route.images or route.article_views:
        return True
    return any(
        session.scalar(select(exists().where(column == route.id)))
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


def _other_ways_to(route: CanonicalRoute, copies: list) -> Iterator[CanonicalRoute]:
    """The same trail from other starts, which the map has no entry for."""
    line = to_shape(route.geometry)
    ends = [Point(line.coords[0]), Point(line.coords[-1])]
    for copy in copies:
        other = to_shape(copy.geometry)
        if copy.area == route.area and any(
            other.distance(end) < SAME_PLACE for end in ends
        ):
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
    by_name: Dict[str, list] = defaultdict(list)
    copies: Dict[str, list] = defaultdict(list)
    for route in shown:
        name = without_via(route.map_name or route.name)
        if route.osm_id is None:
            copies[name].append(route)
        elif route.osm_id < 0:
            by_name[name].append(route)
    found: Dict[int, tuple[CanonicalRoute, str]] = {}
    for map_file in sorted(osm_files.MAPS.glob(f"*{osm_files.MAP_SUFFIX}")):
        ways: Dict[str, list] = defaultdict(list)
        for way in osm_files.named_ways(map_file, by_name.keys()):
            ways[way["tags"]["name"]].append(way)
        for name, parts in ways.items():
            ids = {-part["ref"] for part in parts}
            for route in by_name[name]:
                if route.osm_id not in ids or route.id in found:
                    continue
                near = to_shape(route.geometry).buffer(AROUND)
                members = [
                    part
                    for part in parts
                    if near.contains(
                        Point(part["geometry"][0]["lon"], part["geometry"][0]["lat"])
                    )
                ]
                element = {
                    "type": "relation",
                    "id": route.osm_id,
                    "tags": {"name": name},
                    "members": members,
                }
                why = why_not_a_walk(element)
                if why and not is_liked(route, session):
                    found[route.id] = (route, why)
    for route, why in list(found.values()):
        name = without_via(route.map_name or route.name)
        for copy in _other_ways_to(route, copies[name]):
            if not is_liked(copy, session):
                found[copy.id] = (copy, why)
    return list(found.values())
