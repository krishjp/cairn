"""Imports trails from OpenStreetMap (© OpenStreetMap contributors, ODbL)."""

import json
import logging
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

import requests
from geoalchemy2.shape import from_shape
from shapely.geometry import LineString
from sqlmodel import Session, delete, select

from app.core.constants import DEFAULT_SEED_BBOX
from app.core.db import engine
from app.models.models import CanonicalRoute, SectionSuggestion, TrailPoint
from app.services.osm_lines import MIN_TRAIL_M, join_ways, main_ways, named_trails
from app.services.sections import get_or_create_section, move_sections
from app.services.trail_line import TrailLine, geodesic_length

logger = logging.getLogger(__name__)

OVERPASS_URL = "https://overpass-api.de/api/interpreter"
SAMPLE_FILE = Path(__file__).parent.parent / "sample_data" / "yosemite_trails.json"

ALIAS_TAGS = (
    "alt_name",
    "short_name",
    "official_name",
    "loc_name",
    "old_name",
    "ref",
)
# How far from the trail a named place may be and still count as on it, in metres.
# Peaks, falls and viewpoints are often a little way off; a guidepost stands beside its trail.
POINT_REACH_M = {
    "trailhead": 150.0,
    "peak": 100.0,
    "pass": 60.0,
    "waterfall": 150.0,
    "viewpoint": 100.0,
    "guidepost": 30.0,
}
# The same name again within this distance is the same place
SAME_POINT_M = 500.0
# A section's ends must be this close to a trail's new line to move onto it
MAX_SECTION_MOVE_M = 250.0
# Paths people hike on that need no more than a name to be a trail
PATHS = 'way["highway"~"^(path|footway|track|steps|bridleway)$"]["name"]'
# How long to wait before asking a busy server again
RETRY_WAITS_S = (5, 15)
# Named paths are fetched this far past the area, so those at its edge are whole
EDGE_DEGREES = 0.03


class OverpassError(RuntimeError):
    """The trails couldn't be fetched."""


def _overpass(query: str) -> Optional[List[Dict[str, Any]]]:
    """The query's elements, or None if it failed."""
    headers = {
        "User-Agent": "Cairn-Project/1.0",
        "Content-Type": "application/x-www-form-urlencoded",
    }
    data = None
    for wait in (*RETRY_WAITS_S, None):
        try:
            response = requests.post(
                OVERPASS_URL, data={"data": query}, headers=headers, timeout=200
            )
            response.raise_for_status()
            data = response.json()
            break
        except Exception as e:  # The public server is often busy for a moment
            logger.error(f"Error fetching from Overpass: {e}")
            if wait is None:
                return None
            time.sleep(wait)
    if "remark" in data:  # Overpass reports running out of time or memory like this
        logger.error(f"Overpass sent an incomplete answer: {data['remark']}")
        return None
    return data.get("elements", [])


def fetch_hiking_routes(bbox: str) -> Optional[List[Dict[str, Any]]]:
    """
    Fetch hiking routes from Overpass API within a given bounding box. None if that
    failed.
    bbox format: "lat_min,lon_min,lat_max,lon_max"
    """
    query = f"""
    [out:json][timeout:60];
    (
      relation["route"="hiking"]({bbox});
      way["hiking"="yes"]({bbox});
      way["route"="hiking"]({bbox});
    );
    out geom;
    """
    return _overpass(query)


def fetch_named_paths(bbox: str) -> Optional[List[Dict[str, Any]]]:
    """The paths with a name in and just around a bounding box. None if that failed."""
    south, west, north, east = (float(value) for value in bbox.split(","))
    wider = ",".join(
        f"{value:.5f}"
        for value in (
            south - EDGE_DEGREES,
            west - EDGE_DEGREES,
            north + EDGE_DEGREES,
            east + EDGE_DEGREES,
        )
    )
    return _overpass(f"[out:json][timeout:180];{PATHS}({wider});out geom;")


def _is_inside(element: Dict[str, Any], bbox: str) -> bool:
    south, west, north, east = (float(value) for value in bbox.split(","))
    return any(
        p and south <= p["lat"] <= north and west <= p["lon"] <= east
        for member in element["members"]
        for p in member["geometry"]
    )


def with_named_trails(
    elements: List[Dict[str, Any]], paths: List[Dict[str, Any]], bbox: str
) -> List[Dict[str, Any]]:
    """The hiking routes, and the trails made of named paths that aren't one of them."""
    trails = named_trails(paths, [e for e in elements if e["type"] == "relation"])
    trails = [trail for trail in trails if _is_inside(trail, bbox)]
    # A single way of a trail that is now complete isn't a trail itself
    joined = {member["ref"] for trail in trails for member in trail["members"]}
    return [e for e in elements if e["type"] != "way" or e["id"] not in joined] + trails


def fetch_trail_context(bbox: str) -> Optional[List[Dict[str, Any]]]:
    """
    Fetch the named places beside the trails in a bounding box, and the named
    paths that meet them. None if that failed.
    """
    query = f"""
    [out:json][timeout:180];
    relation["route"="hiking"]({bbox})->.r;
    (
      way(r.r);
      way["hiking"="yes"]({bbox});
      way["route"="hiking"]({bbox});
      {PATHS}({bbox});
    )->.w;
    (
      node(around.w:150)["name"]["natural"~"^(peak|saddle)$"];
      node(around.w:150)["name"]["mountain_pass"="yes"];
      node(around.w:150)["name"]["waterway"="waterfall"];
      node(around.w:150)["name"]["tourism"="viewpoint"];
      node(around.w:150)["name"]["highway"="trailhead"];
      node(around.w:150)["name"]["information"="guidepost"];
    );
    out;
    node(w.w)->.n;
    way(bn.n)["highway"~"^(path|footway|track|steps|bridleway)$"]["name"];
    out geom;
    """
    return _overpass(query)


def osm_element_to_line(element: Dict[str, Any]) -> Optional[LineString]:
    """The line of an OSM way, or the main route of a relation as one line."""
    if element["type"] == "way":
        coords = [(p["lon"], p["lat"]) for p in element.get("geometry", []) if p]
    elif element["type"] == "relation":
        ways = main_ways(element)
        coords = join_ways(ways)
        mapped, kept = sum(map(geodesic_length, ways)), geodesic_length(coords)
        if mapped - kept > 100:
            logger.warning(
                f"Relation {element['id']} branches or has gaps: kept its longest "
                f"continuous line, {kept / 1000:.1f} of {mapped / 1000:.1f} km."
            )
    else:
        return None
    if geodesic_length(coords) == 0:
        return None
    return LineString(coords)


def osm_element_to_wkt(element: Dict[str, Any]) -> Optional[str]:
    """Convert an OSM element (way or relation) with geometry to a WKT LineString."""
    line = osm_element_to_line(element)
    if line is None:
        return None
    return f"LINESTRING({', '.join(f'{lon} {lat}' for lon, lat in line.coords)})"


def _aliases(tags: Dict[str, str], name: str) -> List[str]:
    values = [v.strip() for tag in ALIAS_TAGS for v in tags.get(tag, "").split(";")]
    return [v for v in dict.fromkeys(values) if v and v != name]


def _point_kind(tags: Dict[str, str]) -> Optional[str]:
    if tags.get("highway") == "trailhead":
        return "trailhead"
    if tags.get("mountain_pass") == "yes" or tags.get("natural") == "saddle":
        return "pass"
    if tags.get("natural") == "peak":
        return "peak"
    if tags.get("waterway") == "waterfall":
        return "waterfall"
    if tags.get("information") == "guidepost":
        return "guidepost"
    if tags.get("tourism") == "viewpoint":
        return "viewpoint"
    return None


def find_points(
    element: Dict[str, Any], line: LineString, names: List[str], context: List[Dict]
) -> List[TrailPoint]:
    """The named places along a trail, in order. Doesn't set their route_id."""
    trail = TrailLine.of(line)
    west, south, east, north = line.bounds
    margin = 0.005  # Well over 150 m
    own_ways = {element["id"]} if element["type"] == "way" else set()
    own_ways |= {m.get("ref") for m in element.get("members", [])}
    own_names = {name.casefold() for name in names}
    vertices = set(line.coords)

    found = []
    for other in context:
        tags = other.get("tags", {})
        name = tags.get("name", "").strip()
        if not name or name.casefold() in own_names:
            continue
        if other["type"] == "node":
            kind = _point_kind(tags)
            lon, lat = other["lon"], other["lat"]
            if (
                kind
                and west - margin <= lon <= east + margin
                and south - margin <= lat <= north + margin
            ):
                for at in trail.locate_all(lon, lat, POINT_REACH_M[kind]):
                    found.append((at, name, kind))
        elif other["type"] == "way" and other["id"] not in own_ways:
            for p in other.get("geometry", []):
                if p and (p["lon"], p["lat"]) in vertices:
                    at, _ = trail.locate(p["lon"], p["lat"])
                    found.append((at, f"{name} junction", "junction"))

    points, last_seen = [], {}
    for at, name, kind in sorted(found):
        # Also skips the rest of a stretch that two trails share
        if name not in last_seen or at - last_seen[name] > SAME_POINT_M:
            points.append(TrailPoint(name=name, kind=kind, distance_m=at))
        last_seen[name] = at
    return points


def import_trail(
    element: Dict[str, Any], context: Optional[List[Dict]], session: Session
) -> Optional[CanonicalRoute]:
    """
    Add an OSM way or relation as a trail, or update the trail it became before.
    Without `context`, a known trail keeps the named places it had.
    """
    osm_id = element["id"]
    tags = element.get("tags", {})
    name = tags.get("name") or tags.get("ref") or f"Unnamed Trail {osm_id}"
    line = osm_element_to_line(element)
    if line is None:
        return None

    trail = TrailLine.of(line)
    known = CanonicalRoute.osm_id == osm_id
    if osm_id < 0:  # From named_trails, whose lowest way can change
        if trail.length < MIN_TRAIL_M:
            return None
        ways = [member["ref"] for member in element["members"]]
        known = CanonicalRoute.osm_id.in_([-way for way in ways]) | (
            CanonicalRoute.osm_id.in_(ways) & (CanonicalRoute.name == name)
        )
    # Locked so that nobody adds a section to the old line meanwhile
    route = session.exec(
        select(CanonicalRoute)
        .where(known)
        .order_by(CanonicalRoute.length_m.desc().nulls_last(), CanonicalRoute.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).first()
    if route and not move_sections(route, trail, MAX_SECTION_MOVE_M, session):
        logger.warning(
            f"Kept the old line of {route.name} ({osm_id}): "
            "it has sections that the new one doesn't pass."
        )
        return route

    route = route or CanonicalRoute(osm_id=osm_id, name=name, geometry=None)
    aliases = _aliases(tags, name)
    route.name = name
    route.aliases = "\n".join(aliases) or None
    route.geometry = from_shape(line, srid=4326)
    route.length_m = trail.length
    session.add(route)
    session.flush()

    if context is not None:
        session.exec(delete(TrailPoint).where(TrailPoint.route_id == route.id))
        for point in find_points(element, line, [name, *aliases], context):
            point.route_id = route.id
            session.add(point)
    return route


def import_trails(
    elements: List[Dict[str, Any]], context: Optional[List[Dict]], session: Session
) -> int:
    count = 0
    for element in elements:
        if import_trail(element, context, session):
            count += 1
        session.commit()
    # Hikes that matched nothing get checked against the new trails
    session.exec(delete(SectionSuggestion))
    session.commit()
    logger.info(f"Successfully seeded/updated {count} routes from OSM.")
    return count


def seed_canonical_routes(bbox: str = DEFAULT_SEED_BBOX) -> int:
    """
    Seeds the canonical_routes table with data from OSM.
    Default bbox is roughly the San Francisco area.
    """
    routes = fetch_hiking_routes(bbox)
    paths = fetch_named_paths(bbox) if routes is not None else None
    if routes is None or paths is None:
        # With only one of them, trails would be missing or in there twice
        raise OverpassError("OpenStreetMap didn't answer, so nothing was imported.")
    elements = with_named_trails(routes, paths, bbox)
    if not elements:
        return 0
    context = fetch_trail_context(bbox)
    if context is None:
        logger.warning("Couldn't fetch the named places along the trails.")
    with Session(engine) as session:
        return import_trails(elements, context, session)


def seed_sample_trails() -> int:
    """Seeds a few Yosemite trails and sections from a file, without the network."""
    data = json.loads(SAMPLE_FILE.read_text())
    with Session(engine) as session:
        count = import_trails(data["elements"], data["context"], session)
        for sample in data["sections"]:
            trail = session.exec(
                select(CanonicalRoute).where(CanonicalRoute.osm_id == sample["osm_id"])
            ).one()
            get_or_create_section(
                trail.id, sample["start_m"], sample["end_m"], None, session
            )
            session.commit()
        return count
