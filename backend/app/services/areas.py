"""
The park or forest each trail is in, by its boundary in OpenStreetMap (© OpenStreetMap
contributors, ODbL). A trail that isn't clearly in one gets none.
"""

import re
from dataclasses import dataclass
from typing import Any, Dict, Iterable, List, Optional

import shapely
from geoalchemy2.shape import to_shape
from shapely.geometry import LineString, MultiLineString, box
from shapely.geometry.base import BaseGeometry
from shapely.ops import polygonize, unary_union
from sqlalchemy.orm import aliased
from sqlmodel import Session, func, or_, select

from app.models.models import CanonicalRoute, OfficialTrail
from app.services.trail_line import METERS_PER_DEGREE

# Names people know a place by. Others with a boundary are owners, such as "Bureau of
# Land Management", or laid over a park, such as "Yosemite Wilderness".
NAMED_LIKE = (
    "(Park|Forest|Monument|Preserve|Reserve|Open Space|Recreation Area|Refuge|"
    "Seashore|Lakeshore|Shoreline|Beach|Grassland)$"
)
KINDS = (
    f'["name"~"{NAMED_LIKE}"]["name"!~"Biosphere"]["boundary"="protected_area"]',
    f'["name"~"{NAMED_LIKE}"]["leisure"~"^(nature_reserve|park)$"]',
    # National parks abroad have names in other languages
    '["name"]["boundary"="protected_area"]["protect_class"="2"]',
    '["name"]["boundary"="national_park"]',
)
# Where areas overlap, the first of these is what people call the place: the forest, not
# the monument made of a part of it. Then the smallest, which says the most.
COMES_FIRST = ("Park", "Forest", "Monument")
# This much of a trail has to be in an area, so that one crossing into the forest next
# door gets neither name
MIN_SHARE_INSIDE = 0.95
# Boundaries are drawn about this exactly, so a trail beside one counts as inside, if
# this much of it really is. One along the line between two parks is in neither.
BOUNDARY_M = 30.0
MIN_SHARE_CERTAIN = 0.8


@dataclass
class Area:
    name: str
    shape: BaseGeometry
    rank: int = 0


def is_named_area(tags: Dict[str, str]) -> bool:
    """The same as KINDS, for tags we already have."""
    name, boundary = tags.get("name", ""), tags.get("boundary")
    if not name:
        return False
    if boundary == "national_park":
        return True
    if boundary == "protected_area" and tags.get("protect_class") == "2":
        return True
    if not re.search(NAMED_LIKE, name):
        return False
    is_protected = boundary == "protected_area" and "Biosphere" not in name
    return is_protected or tags.get("leisure") in ("nature_reserve", "park")


def areas_query(bbox: str) -> str:
    """
    For the areas that touch a bounding box: those whose boundary passes through it, and
    those all around it, which its middle is in.
    """
    south, west, north, east = (float(value) for value in bbox.split(","))
    crossing = "".join(f"way{kind}({bbox});relation{kind}({bbox});" for kind in KINDS)
    around = "".join(f"area.here{kind};" for kind in KINDS)
    return f"""
    [out:json][timeout:180];
    is_in({(south + north) / 2:.6f},{(west + east) / 2:.6f})->.here;
    ({around})->.around;
    ({crossing}way(pivot.around);relation(pivot.around););
    out geom;
    """


def _line(points: Optional[List[Optional[Dict[str, float]]]]) -> Optional[LineString]:
    coords = [(p["lon"], p["lat"]) for p in points or [] if p]
    return LineString(coords) if len(coords) > 1 else None


def _polygon(lines: Iterable[Optional[LineString]]) -> BaseGeometry:
    """What the lines enclose. A ring with a gap in it encloses nothing."""
    noded = unary_union(MultiLineString([line for line in lines if line]))
    return unary_union(list(polygonize(noded)))


def _rank(tags: Dict[str, str]) -> int:
    if tags.get("protect_class") == "2":  # A national park, in any language
        return 0
    last_word = tags["name"].split()[-1]
    return (*COMES_FIRST, last_word).index(last_word)


def read_areas(elements: List[Dict[str, Any]]) -> List[Area]:
    """The areas in an answer to `areas_query`, the one to prefer first."""
    areas = []
    for element in elements:
        tags = element.get("tags", {})
        if not tags.get("name", "").strip():
            continue
        if element["type"] == "way":
            shape = _polygon([_line(element.get("geometry"))])
        else:
            inner, outer = [], []
            for member in element.get("members", []):
                if member["type"] == "way":
                    ring = inner if member.get("role") == "inner" else outer
                    ring.append(_line(member.get("geometry")))
            shape = _polygon(outer).difference(_polygon(inner))
        if not shape.is_empty:
            shapely.prepare(shape)
            areas.append(Area(tags["name"].strip(), shape, _rank(tags)))
    return sorted(areas, key=lambda area: (area.rank, area.shape.area))


def area_of(line: LineString, areas: List[Area]) -> Optional[str]:
    """The name of the area that the trail is in. None if unsure."""
    for area in areas:
        if not area.shape.intersects(line):
            continue
        outside = line.difference(area.shape)
        if outside.length > (1 - MIN_SHARE_CERTAIN) * line.length:
            continue
        if outside.length:
            reach = BOUNDARY_M / METERS_PER_DEGREE
            beside = area.shape.intersection(outside.buffer(2 * reach))
            outside = outside.difference(beside.buffer(reach))
        if outside.length <= (1 - MIN_SHARE_INSIDE) * line.length:
            return area.name
    return None


def with_area():
    """
    Selects the ids of the trails and sections that can have an area: those from a map.
    Routes that hikers named have none.
    """
    trail = aliased(CanonicalRoute)
    from_official = select(OfficialTrail.route_id).where(
        OfficialTrail.route_id.is_not(None)
    )
    return (
        select(CanonicalRoute.id)
        .join(
            trail,
            trail.id == func.coalesce(CanonicalRoute.parent_id, CanonicalRoute.id),
        )
        .where(or_(trail.osm_id.is_not(None), trail.id.in_(from_official)))
    )


def set_areas(
    areas: List[Area], bbox: str, session: Session, are_all: bool = True
) -> tuple[int, int]:
    """
    Stores the area of each trail that touches a bounding box, given the areas that do.
    If these aren't all of them, a trail in none of them keeps what it had. Returns how
    many trails have one now, and how many don't. Doesn't commit.
    """
    south, west, north, east = (float(value) for value in bbox.split(","))
    found = none = 0
    routes = session.exec(
        select(CanonicalRoute)
        .where(
            CanonicalRoute.id.in_(with_area()),
            func.ST_Intersects(
                CanonicalRoute.geometry,
                func.ST_MakeEnvelope(west, south, east, north, 4326),
            ),
        )
        .order_by(CanonicalRoute.id)
    ).all()
    for route in routes:
        line = to_shape(route.geometry)
        area = area_of(line, areas)
        # The area of a trail that leaves the box may not touch the box itself
        if area or (are_all and box(west, south, east, north).covers(line)):
            route.area = area
            session.add(route)
        found, none = found + bool(route.area), none + (not route.area)
    return found, none
