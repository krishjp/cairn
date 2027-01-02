"""Imports trails from OpenStreetMap (© OpenStreetMap contributors, ODbL)."""

import json
import logging
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

import numpy as np
import requests
from geoalchemy2.shape import from_shape, to_shape
from shapely.geometry import LineString
from sqlmodel import Session, delete, func, select

from app.core.constants import DEFAULT_SEED_BBOX
from app.models.models import (
    CanonicalRoute,
    ImportedArea,
    SectionSuggestion,
    TrailApproach,
    TrailPoint,
)
from app.services.areas import Area, areas_query, read_areas, set_areas
from app.services.bike_in import set_bike_ins
from app.services.approaches import (
    PathNetwork,
    join_way,
    suggest_approach,
    with_way_back,
)
from app.services.ends import chosen_end, end_line, suggest_end
from app.services.official import (
    added_before,
    compare_official,
    fetch_official_trails,
    overlap,
    shares,
    used_line,
)
from app.services.hiding import may_hide
from app.services.last_stretch import (
    AT_PLACE_M,
    Places,
    as_before,
    find_stretch,
    places_in,
    with_stretch,
)
from app.services.osm_files import (
    DRIVING_TAGS,
    PATH_KINDS,
    ROAD_KINDS,
    MapFileError,
    find_map,
    map_date,
    read_map,
)
from app.services.osm_lines import MIN_TRAIL_M, join_ways, main_ways, named_trails
from app.services.sections import get_or_create_section, move_points, move_sections
from app.services.trail_lock import changing_trails
from app.services.sac_scale import grades_of
from app.services.trail_line import (
    METERS_PER_DEGREE,
    TrailLine,
    facing,
    geodesic_length,
)
from app.services.trail_names import have_same_name, name_via
from app.services.trail_rules import (
    CLOSED,
    MIN_CLOSED_M,
    closed_part,
    is_inactive,
    why_left_out,
    why_not_a_walk,
)
from app.services.turning import turn_round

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
PATHS = f'way["highway"~"^({"|".join(PATH_KINDS)})$"]["name"]'
# Roads people can drive or be dropped off on
_ROAD = f'way["highway"~"^({"|".join(ROAD_KINDS)})$"]'
# motorcar, the narrower tag, has the last word
ROADS = [
    f'{_ROAD}["motorcar"="yes"]',
    _ROAD + "".join(f'["{tag}"!~"^(no|private)$"]' for tag in DRIVING_TAGS),
]
# Roads closed to drivers that can be walked, such as fire roads
GATED = [
    *(
        f'{_ROAD}["{tag}"~"^(no|private)$"]["motorcar"!="yes"]'
        '["access"!~"^(no|private)$"]["foot"!~"^(no|private)$"]'
        for tag in DRIVING_TAGS
        if tag != "access"
    ),
    f'{_ROAD}["access"~"^(no|private)$"]["motorcar"!="yes"]'
    '["foot"~"^(yes|designated)$"]',
]
# How long to wait before asking a busy server again
RETRY_WAITS_S = (5, 15)
# Named paths are fetched this far past the area, so those at its edge are whole
EDGE_DEGREES = 0.03

# Hikes known to need the way to their start, which services.approaches otherwise asks an
# admin about: OpenStreetMap names only the last part, far up another trail. By that
# part's id: the trail that leads to it, under any id it may have, and where people set
# out on it.
APPROACHES = {
    # Angels Landing, from the Grotto on the West Rim Trail
    14326868: ((6014581, 14326789), (-112.95153, 37.25997)),
    # Half Dome, from Happy Isles on the John Muir Trail
    16315186: ((1244828,), (-119.55778, 37.73282)),
}
LEAD_IDS = {id for ids, _ in APPROACHES.values() for id in ids}
# A trail's start must be this close to the trail that leads to it, and that trail this
# close to where people set out
APPROACH_REACH_M = 100.0
# Two entries are one trail if this share of each line is this close to the other, in
# metres. Trails of different names can share nearly all of their way, like Zion's East
# Rim Trail and the stage of the Hayduke Trail along it (95%), so those need more.
SAME_NAME_OVERLAP = (0.75, 30.0)
OTHER_NAME_OVERLAP = (0.97, 15.0)


class OverpassError(RuntimeError):
    """The trails couldn't be fetched."""


@dataclass
class ImportRun:
    """
    The trails imported so far, the names of others that turned out to be one, and the
    paths, roads and places around them, if known. The rest is what the owner may want
    to know: names and why they were left out, with our trail if we have it, and the
    trails that couldn't be changed.
    """

    network: Optional[PathNetwork] = None
    places: Optional[Places] = None
    done: set[int] = field(default_factory=set)
    other_names: Dict[int, List[str]] = field(default_factory=dict)
    left_out: List[tuple[str, str, Optional[int]]] = field(default_factory=list)
    unchanged: Dict[int, str] = field(default_factory=dict)


@dataclass
class MapData:
    """What an import needs from the internet. `missing` says what didn't answer."""

    bbox: str
    elements: List[Dict[str, Any]]
    context: Optional[List[Dict[str, Any]]] = None
    network: Optional[PathNetwork] = None
    official: Optional[List[Dict[str, Any]]] = None
    areas: Optional[List[Area]] = None
    has_all_areas: bool = True
    source: str = "OpenStreetMap's server"
    missing: List[str] = field(default_factory=list)


def _overpass(query: str) -> Optional[List[Dict[str, Any]]]:
    """The query's elements, or None if it failed."""
    headers = {
        "User-Agent": "Ometto-Project/1.0",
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
    relation["route"="hiking"]({bbox})->.r;
    (
      relation.r;
      way["hiking"="yes"]({bbox});
      way["route"="hiking"]({bbox});
    );
    out geom;
    way(r.r);
    out tags;
    """
    elements = _overpass(query)
    return None if elements is None else with_way_tags(elements)


def with_way_tags(elements: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """
    Puts the tags of the routes' ways, which come after them without a line, on their
    members.
    """
    tags = {
        element["id"]: element.get("tags", {})
        for element in elements
        if element["type"] == "way" and "geometry" not in element
    }
    routes = [e for e in elements if e["type"] != "way" or "geometry" in e]
    for route in routes:
        for member in route.get("members", []):
            if member["type"] == "way" and member.get("ref") in tags:
                member["tags"] = tags[member["ref"]]
    return routes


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


def fetch_access(bbox: str) -> Optional[List[Dict[str, Any]]]:
    """
    Where the trails in a bounding box can be reached: points shared with a road, the
    roads for their names, parking, bus stops, and trailheads for their names. None if
    that failed.
    """
    query = f"""
    [out:json][timeout:180];
    relation["route"="hiking"]({bbox})->.r;
    (way(r.r)({bbox}); {PATHS}({bbox}); {"".join(f"{road}({bbox});" for road in GATED)})->.p;
    node(w.p)->.n;
    ({"".join(road.replace("way", "way(bn.n)", 1) + ";" for road in ROADS)})->.roads;
    node(w.roads)->.m;
    node.n.m;
    out;
    way.roads["name"];
    out body;
    nwr(around.p:75)["amenity"="parking"]["access"!~"^(no|private)$"];
    out center;
    node(around.p:75)["highway"~"^(bus_stop|trailhead)$"];
    out;
    """
    return _overpass(query)


def fetch_links(bbox: str) -> Optional[List[Dict[str, Any]]]:
    """
    Paths without a name that are open to people. Never trails, but the way to one can
    go along them. None if that failed: without them, ways there go the long way round.
    """
    kinds = "|".join((*PATH_KINDS, "pedestrian"))
    gated = "".join(f"{road}({bbox});" for road in GATED)
    query = f"""
    [out:json][timeout:180];
    (way["highway"~"^({kinds})$"][!"name"]
      ["access"!~"^(no|private)$"]["foot"!~"^(no|private)$"]({bbox});
    way["highway"~"^({kinds})$"][!"name"]["foot"~"^(yes|designated)$"]({bbox});{gated});
    out geom;
    """
    return _overpass(query)


def fetch_areas(bbox: str) -> Optional[List[Area]]:
    """The parks and forests that touch a bounding box. None if that failed."""
    elements = _overpass(areas_query(bbox))
    return None if elements is None else read_areas(elements)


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
    """
    The hiking routes, and the trails made of named paths that aren't one of them. Has
    closed ones too, for import_trails to tell which trails we have are closed. A single
    way is a trail only if it is neither: not a named path, which is in one of them or
    too short, nor a stretch of a route, nor too short itself.
    """
    routes = [e for e in elements if e["type"] == "relation"]
    trails = named_trails(paths, routes) + named_trails(paths, routes, closed=True)
    trails = [trail for trail in trails if _is_inside(trail, bbox)]
    parts = {path["id"] for path in paths}
    parts |= {
        member.get("ref")
        for route in routes
        for member in route.get("members", [])
        if member.get("type") == "way"  # Nodes have numbers of their own
    }

    def is_trail(element: Dict[str, Any]) -> bool:
        if element["type"] != "way":
            return True
        line = osm_element_to_line(element)
        return (
            element["id"] not in parts
            and line is not None
            and geodesic_length(line.coords) >= MIN_TRAIL_M
        )

    return [element for element in elements if is_trail(element)] + trails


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
      node(around.w:300)["name"]["waterway"="waterfall"];
      node(around.w:300)["name"]["tourism"="viewpoint"];
      node(around.w:150)["name"]["highway"="trailhead"];
      node(around.w:150)["name"]["information"="guidepost"];
    );
    out;
    node(w.w)->.n;
    way(bn.n)["highway"~"^(path|footway|track|steps|bridleway)$"]["name"];
    out geom;
    nwr(around.w:200)["name"]["natural"="water"];
    out center;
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
        if not name:
            continue
        is_own = name.casefold() in own_names
        if other["type"] == "node":
            kind = _point_kind(tags)
            lon, lat = other["lon"], other["lat"]
            if (
                kind
                and west - margin <= lon <= east + margin
                and south - margin <= lat <= north + margin
            ):
                for at in trail.locate_all(lon, lat, POINT_REACH_M[kind]):
                    # What a trail is named after isn't news along it, but at its end
                    # it tells imports that the trail goes there
                    if not is_own or (
                        kind in ("viewpoint", "waterfall")
                        and at >= trail.length - AT_PLACE_M
                    ):
                        found.append((at, name, kind))
        elif other["type"] == "way" and other["id"] not in own_ways and not is_own:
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


def _known_way(ids: List[int], line: LineString, session: Session) -> Optional[Dict]:
    """
    The way to a trail in APPROACHES, as TrailApproach keeps it. None for other trails,
    or if the trail that leads there isn't in the database or has changed.
    """
    known = next((APPROACHES[id] for id in ids if id in APPROACHES), None)
    if not known:
        return None
    lead_ids, trailhead = known
    lead = session.exec(
        select(CanonicalRoute)
        .where(CanonicalRoute.osm_id.in_([*lead_ids, *(-id for id in lead_ids)]))
        .order_by(CanonicalRoute.length_m.desc().nulls_last(), CanonicalRoute.id)
    ).first()
    if not lead:
        return None
    lead_line = TrailLine.of(lead.geometry)
    set_out, away = lead_line.locate(*trailhead)
    turn_off, gap = min(
        (lead_line.locate(*end) for end in (line.coords[0], line.coords[-1])),
        key=lambda found: found[1],
    )
    if max(away, gap) > APPROACH_REACH_M:
        return None
    way_there = list(lead_line.slice(*sorted((set_out, turn_off))).coords)
    if set_out > turn_off:
        way_there.reverse()
    return {
        "start": None,
        "via": lead.name,
        "length_m": round(abs(turn_off - set_out), 1),
        "line": [list(point) for point in way_there],
    }


def _same_trail(
    element: Dict[str, Any], line: LineString, run: ImportRun, session: Session
) -> Optional[CanonicalRoute]:
    """
    The trail we have along the same ground, which OpenStreetMap can have under several
    ids: as a path, as the hiking route made of it, or under another name. A path that
    became a hiking route of its name can be any part of it, however short.
    """
    name = _name_of(element)
    its_ways = {m.get("ref") for m in element.get("members", [])}
    reach = SAME_NAME_OVERLAP[1] / METERS_PER_DEGREE * 2
    routes = session.exec(
        select(CanonicalRoute)
        .where(
            CanonicalRoute.parent_id.is_(None),
            func.ST_DWithin(CanonicalRoute.geometry, from_shape(line, 4326), reach),
        )
        .order_by(CanonicalRoute.id)
    ).all()
    found = []
    for route in routes:
        is_same_name = have_same_name(route.map_name or route.name, name)
        share, reach_m = SAME_NAME_OVERLAP if is_same_name else OTHER_NAME_OVERLAP
        lines = [to_shape(route.geometry)]
        approach = session.get(TrailApproach, route.id)
        if approach and approach.status == "joined":  # OpenStreetMap has only the rest
            whole = TrailLine.of(lines[0])
            way_there = approach.ways[0]["length_m"]
            if way_there < whole.length:
                lines.append(whole.slice(way_there, whole.length))
        is_part = (
            is_same_name
            and route.osm_id is not None
            and abs(route.osm_id) in its_ways
            and route.id not in run.done
        )
        best = max(
            shares(ours, line, reach_m)[0] if is_part else overlap(line, ours, reach_m)
            for ours in lines
        )
        if best >= share:
            found.append((is_same_name, best, route))
    return max(found, key=lambda f: f[:2])[2] if found else None


def _name_of(element: Dict[str, Any]) -> str:
    tags = element.get("tags", {})
    return tags.get("name") or tags.get("ref") or f"Unnamed Trail {element['id']}"


def _is_known(element: Dict[str, Any], name: str):
    """The condition for the trails an element became before."""
    osm_id = element["id"]
    if osm_id > 0:
        return CanonicalRoute.osm_id == osm_id
    # From named_trails, whose lowest way can change
    ways = [member["ref"] for member in element["members"]]
    known_as = func.coalesce(CanonicalRoute.map_name, CanonicalRoute.name)
    # A trail to a place has a number of its own: see services.place_trails
    return CanonicalRoute.osm_id.in_([osm_id, *(-way for way in ways)]) | (
        CanonicalRoute.osm_id.in_(ways)
        & ((known_as == name) | known_as.startswith(f"{name} via ", autoescape=True))
    )


def _left_as_it_is(
    element: Dict[str, Any], why: str, run: ImportRun, session: Session
) -> Optional[CanonicalRoute]:
    """
    The trail we have already for an element that isn't imported, if any. People have
    rated it, so it is only logged for an admin to look at.
    """
    name, line = _name_of(element), osm_element_to_line(element)
    route = session.exec(
        select(CanonicalRoute)
        .where(_is_known(element, name))
        .order_by(CanonicalRoute.length_m.desc().nulls_last(), CanonicalRoute.id)
    ).first()
    if not route and line:
        route = _same_trail(element, line, run, session)
        if route and not have_same_name(route.map_name or route.name, name):
            route = None
    if not route:
        run.left_out.append((name, why, None))
        logger.info(f"Left out {name} ({element['id']}): it {why}.")
    elif route.id not in run.done:  # Otherwise only a part of it is meant
        run.left_out.append((route.name, why, route.id))
        logger.warning(
            f"{route.name} (trail {route.id}) {why} on OpenStreetMap ({element['id']}). "
            "It was left as it is."
        )
        return route
    return None


def _from_trailhead(
    line: LineString,
    route: Optional[CanonicalRoute],
    run: ImportRun,
    session: Session,
) -> LineString:
    """
    The line from the end people can reach, if that is only one of them. Otherwise it
    keeps the direction the trail has. A trail we have is turned round to match.
    """
    if route:
        line = facing(line, to_shape(route.geometry))
    if not run.network or not run.network.starts_at_wrong_end(line):
        return line
    if route and not turn_round(route, session):
        run.unchanged[route.id] = "a name or notice has a mile marker, so not turned"
        logger.warning(
            f"{route.name} (trail {route.id}) still starts at its far end: a section's "
            "name or a notice has a mile marker."
        )
        return line
    if route:
        logger.info(f"Turned {route.name} (trail {route.id}) round.")
    return line.reverse()


def _on_to_a_place(
    name: str,
    line: LineString,
    route: Optional[CanonicalRoute],
    run: ImportRun,
    session: Session,
) -> LineString:
    """The line, and on from its end to a viewpoint or waterfall, if one is close."""
    if run.network and run.places:
        stretch = find_stretch(name, line, run.places, run.network)
        if not stretch and not route:
            # Nobody has hiked a new one yet, so it can go the other way. Where it would
            # start has to be a place where people can.
            there = line.reverse()
            if run.network.can_start_at(there.coords[0][:2]):
                stretch = find_stretch(name, there, run.places, run.network)
                line = there if stretch else line
        return with_stretch(line, stretch) if stretch else line
    if route and _ends_at_a_place(route, session):
        return as_before(line, to_shape(route.geometry))
    return line


def _ends_at_a_place(route: CanonicalRoute, session: Session) -> bool:
    """Whether a viewpoint or waterfall we know of is where the trail ends."""
    point = session.exec(
        select(TrailPoint.id).where(
            TrailPoint.route_id == route.id,
            TrailPoint.kind.in_(("viewpoint", "waterfall")),
            TrailPoint.distance_m >= TrailLine.of(route.geometry).length - AT_PLACE_M,
        )
    ).first()
    return point is not None


def import_trail(
    element: Dict[str, Any],
    context: Optional[List[Dict]],
    session: Session,
    run: Optional[ImportRun] = None,
) -> Optional[CanonicalRoute]:
    """
    Add an OSM way or relation as a trail, or update the trail it became before. None if
    it isn't a trail of its own, or is one we have under another name or from this run.
    Without `context`, a known trail keeps the named places it had.
    """
    run = run or ImportRun()
    osm_id = element["id"]
    tags = element.get("tags", {})
    name = _name_of(element)
    line = osm_element_to_line(element)
    if line is None:
        return None
    trail = TrailLine.of(line)
    if osm_id < 0 and trail.length < MIN_TRAIL_M:
        return None
    # Locked so that nobody adds a section to the old line meanwhile. Logging or rating
    # a hike on it doesn't wait for this kind of lock, unless its osm_id changes.
    route = session.exec(
        select(CanonicalRoute)
        .where(_is_known(element, name))
        .order_by(CanonicalRoute.length_m.desc().nulls_last(), CanonicalRoute.id)
        .with_for_update(key_share=True)
        .execution_options(populate_existing=True)
    ).first()
    if not route:
        route = added_before(name, line, session)
        if route:
            route.osm_id = osm_id
    # Before its line, which may have to stay as it was. Never shown again here, since
    # somebody may have hidden it
    why_hidden = "out of use" if is_inactive(element) else why_not_a_walk(element)
    if route and why_hidden and may_hide(route, why_hidden != "out of use", session):
        route.is_inactive = True
        session.add(route)
        logger.info(f"Hid {name} ({osm_id}), which is {why_hidden}.")
    line = used_line(route, session) or line
    if route and route.way_back:
        whole = with_way_back(line, route.way_back)
        if whole is None:
            logger.warning(f"Kept the old line of {name} ({osm_id}): its gap moved.")
            run.unchanged[route.id] = "the gap in its loop moved, so it kept its line"
            return route
        line = whole
    trail = TrailLine.of(line)
    approach = None
    if route:  # Read again now that it's locked, since an admin may have answered
        approach = session.get(TrailApproach, route.id, populate_existing=True)
    new_way = None
    if not approach or approach.status == "pending":
        ids = [osm_id, -osm_id, route.osm_id if route else None]
        new_way = _known_way(ids, line, session)
    way = approach.ways[0] if approach and approach.status == "joined" else new_way
    if way:
        whole = join_way(way["line"], line)
        if whole is None:
            logger.warning(f"Kept the old line of {name} ({osm_id}): its start moved.")
            if route:
                run.unchanged[route.id] = "its start moved, so it kept its old line"
            return route
        missing_share = way["length_m"] / trail.length
        line, trail = whole, TrailLine.of(whole)
    elif end := chosen_end(route, session):
        line = end_line(line, end.starts[0]["at"], end.at)
        if line is None:
            logger.warning(f"Kept the old line of {name} ({osm_id}): it moved.")
            run.unchanged[route.id] = "its end moved, so it kept its old line"
            return route
        trail = TrailLine.of(line)
    else:
        line = _from_trailhead(line, route, run, session)
        trail = TrailLine.of(line)
    if not chosen_end(route, session) and not used_line(route, session):
        line = _on_to_a_place(name, line, route, run, session)
        trail = TrailLine.of(line)
    if not route and (same := _same_trail(element, line, run, session)):
        if same.id in run.done or not have_same_name(same.map_name or same.name, name):
            run.other_names.setdefault(same.id, []).append(name)
            return None
        # Keeps its hikes and ratings, and is updated from this element from now on
        same.osm_id = osm_id
        session.flush()
        return import_trail(element, context, session, run)
    if route and not move_sections(route, trail, MAX_SECTION_MOVE_M, session):
        logger.warning(
            f"Kept the old line of {route.name} ({osm_id}): "
            "it has sections that the new one doesn't pass."
        )
        run.unchanged[route.id] = "a section isn't on its new line, so it kept the old"
        return route

    # Places along it and suggested parts are measured on the old line. Changed with
    # it, so that an import that stops here leaves none in the wrong place.
    old = TrailLine.of(route.geometry) if route else None
    if old and not np.array_equal(old.points, trail.points):
        if context is None:
            move_points(route, old, trail, MAX_SECTION_MOVE_M, session)
        # Not one an upload holds, since that can be waiting for the trail. It goes at
        # the end of the import.
        suggested = (
            select(SectionSuggestion.activity_id)
            .where(SectionSuggestion.route_id == route.id)
            .with_for_update(skip_locked=True)
        )
        session.exec(
            delete(SectionSuggestion).where(
                SectionSuggestion.activity_id.in_(suggested)
            )
        )

    is_new = route is None
    route = route or CanonicalRoute(osm_id=osm_id, name=name, geometry=None)
    aliases = _aliases(tags, name)
    # Where an admin picked the start, the name says which way it goes
    picked = approach and approach.status == "joined" and approach.decided_at
    mapped = name_via(name, way) if picked else name
    if route.map_name is None:
        route.name = mapped
    else:  # An admin's name stays
        route.map_name = mapped
        aliases = [a for a in dict.fromkeys([*aliases, mapped]) if a != route.name]
    route.aliases = "\n".join(aliases) or None
    route.geometry = from_shape(line, srid=4326)
    route.length_m = trail.length
    # An agency's line isn't on the paths of the map
    is_official = not is_new and used_line(route, session) is not None
    on_map = osm_element_to_line(element) if is_official else line
    route.sac_scale = grades_of(element, on_map.coords)
    if is_new and why_hidden:
        route.is_inactive = True
        logger.info(f"Hid {name} ({osm_id}), which is {why_hidden}.")
    session.add(route)
    session.flush()
    if new_way:
        approach = approach or TrailApproach(route_id=route.id, missing_share=0)
        approach.status, approach.ways = "joined", [new_way]
        approach.missing_share = missing_share
        session.add(approach)

    if context is not None:
        session.exec(delete(TrailPoint).where(TrailPoint.route_id == route.id))
        for point in find_points(element, line, [name, *aliases], context):
            point.route_id = route.id
            session.add(point)
    return route


def import_trails(
    elements: List[Dict[str, Any]],
    context: Optional[List[Dict]],
    session: Session,
    network: Optional[PathNetwork] = None,
    official: Optional[tuple[List[Dict], str]] = None,
    run: Optional[ImportRun] = None,
) -> int:
    """
    With a `network`, trails start where people can reach them, and an admin is asked
    about those nobody can start on, and with `context` also about those that go on past
    the place they are named after. With `official` trails and their bbox, an admin is
    also asked about those that differ or are missing. A `run` is filled in with what
    happened. Each trail is saved when it's done, so stopping this leaves whole trails,
    and running it again does the rest.
    """
    count, lines, run = 0, {}, run or ImportRun()
    run.network = network
    run.places = places_in(context) if context is not None else None

    def order(element: Dict[str, Any]) -> int:
        """Hikes that need another trail's line right after it, so they keep their name"""
        id = abs(element["id"])
        return 0 if id in LEAD_IDS else 1 if id in APPROACHES else 2

    # The paths of hiking routes, which are for hikers whatever they are called
    on_routes = {
        member.get("ref")
        for element in elements
        if element["type"] == "relation" and element["id"] > 0
        for member in element.get("members", [])
    }
    left_out = []
    for element in sorted(elements, key=order):
        why = why_left_out(element, on_routes)
        if why:
            left_out.append((element, why))
            continue
        closed_m, share = closed_part(element)
        if closed_m >= MIN_CLOSED_M:
            logger.warning(
                f"{share:.0%} of {_name_of(element)} ({element['id']}) is closed to "
                "hikers on OpenStreetMap. Its trail may need a notice."
            )
        route = import_trail(element, context, session, run)
        if route:
            count += 1
            run.done.add(route.id)
            line = osm_element_to_line(element)
            if route.way_back:
                line = with_way_back(line, route.way_back) or line
            if network and not used_line(route, session):
                if not chosen_end(route, session):
                    suggest_approach(route, line, network, session)
                if context is not None:
                    suggest_end(route, line, context, network, session)
            approach = session.get(TrailApproach, route.id)
            if approach and approach.status == "joined":
                line = join_way(approach.ways[0]["line"], line) or line
            lines[route.id] = (route.name, line)
        session.commit()
    closed, roads = [], []
    for element, why in left_out:
        route = _left_as_it_is(element, why, run, session)
        if route:
            lines.setdefault(route.id, (route.name, to_shape(route.geometry)))
        line = osm_element_to_line(element)
        if line:
            (closed if why == CLOSED else roads).append(line)
    # Last, since importing a trail replaces its aliases
    for route_id, names in run.other_names.items():
        route = session.get(CanonicalRoute, route_id)
        aliases = [*(route.aliases or "").split("\n"), *names]
        aliases = [a for a in dict.fromkeys(aliases) if a and a != route.name]
        route.aliases = "\n".join(aliases) or None
        logger.info(f"{route.name} is also mapped as {', '.join(names)}.")
    session.commit()
    if official:
        features, bbox = official
        compare_official(features, lines, bbox, session, network, closed, roads)
    # Hikes that matched nothing get checked against the new trails
    session.exec(delete(SectionSuggestion))
    session.commit()
    logger.info(f"Successfully seeded/updated {count} routes from OSM.")
    return count


@dataclass
class _Answers:
    """What OpenStreetMap has for an area. None is for what couldn't be fetched."""

    routes: Optional[List[Dict[str, Any]]]
    paths: Optional[List[Dict[str, Any]]]
    context: Optional[List[Dict[str, Any]]] = None
    access: Optional[List[Dict[str, Any]]] = None
    areas: Optional[List[Area]] = None
    source: str = MapData.source
    # Ids of routes, and names of parks, that a file doesn't have all of
    cut_off: set[int] = field(default_factory=set)
    cut_off_areas: List[str] = field(default_factory=list)
    # Paths without a name. None if they couldn't be fetched
    links: Optional[List[Dict[str, Any]]] = field(default_factory=list)
    # Trails along them to places that nothing else leads to. Only from a file, since
    # the server would have to send every path of a wide area
    to_places: List[Dict[str, Any]] = field(default_factory=list)


def _from_file(bbox: str) -> Optional[_Answers]:
    """From a downloaded file, if there is one with all of the area."""
    map_file = find_map(bbox)
    if not map_file:
        return None
    try:
        found = read_map(map_file, bbox, EDGE_DEGREES)
    except MapFileError as e:
        logger.error(f"{e} Asking the server instead.")
        return None
    # The server has the whole of a park that goes on in the next state
    areas = fetch_areas(bbox) if found.cut_off_areas else None
    return _Answers(
        routes=found.routes,
        paths=found.paths,
        context=found.context,
        access=found.access,
        links=found.links,
        to_places=found.to_places,
        areas=read_areas(found.areas) if areas is None else areas,
        source=f"{map_file.name}, from {map_date(map_file) or 'an unknown date'}",
        cut_off=found.cut_off,
        cut_off_areas=found.cut_off_areas if areas is None else [],
    )


def _from_server(bbox: str) -> _Answers:
    routes = fetch_hiking_routes(bbox)
    paths = fetch_named_paths(bbox) if routes is not None else None
    if not routes and not paths:
        return _Answers(routes, paths)
    return _Answers(
        routes=routes,
        paths=paths,
        context=fetch_trail_context(bbox),
        access=fetch_access(bbox),
        links=fetch_links(bbox),
        areas=fetch_areas(bbox),
    )


def fetch_map_data(bbox: str) -> MapData:
    """
    Everything an import needs: from a file that app.get_map downloaded, or else from
    the internet. Uses no database.
    """
    found = _from_file(bbox) or _from_server(bbox)
    if found.routes is None or found.paths is None:
        # With only one of them, trails would be missing or in there twice
        raise OverpassError("OpenStreetMap didn't answer, so nothing was imported.")
    elements = with_named_trails(found.routes, found.paths, bbox)
    elements += found.to_places
    # Only now, so that the parts of a route we have don't become a trail of their own
    logger.info(f"Trails come from {found.source}.")
    data = MapData(bbox, [], found.context, source=found.source)
    for element in elements:
        if element["type"] == "relation" and element["id"] in found.cut_off:
            name = element.get("tags", {}).get("name", f"route {element['id']}")
            data.missing.append(f"{name}, which goes on past the end of the map file")
        else:
            data.elements.append(element)
    if not data.elements:
        return data
    if data.context is None:
        data.missing.append("the named places along the trails")
    if found.access is None or found.links is None:
        data.missing.append("where the trails can be reached")
    else:
        network = found.routes + found.paths + found.links + found.to_places
        data.network = PathNetwork(network, found.access, bbox)
    data.official = fetch_official_trails(bbox)
    if data.official is None:
        data.missing.append("the official trails to compare them with")
    data.areas = found.areas
    if data.areas is None:
        data.missing.append("which parks the trails are in")
    if found.cut_off_areas:
        data.has_all_areas = False
        parks = ", ".join(sorted(set(found.cut_off_areas)))
        data.missing.append(f"which trails are in {parks}, which the file has part of")
    for what in data.missing:
        logger.warning(f"Couldn't fetch {what}.")
    return data


def import_map_data(
    data: MapData, session: Session, run: Optional[ImportRun] = None
) -> int:
    if not data.elements:
        return 0
    official = (data.official, data.bbox) if data.official else None
    count = import_trails(
        data.elements, data.context, session, data.network, official, run
    )
    if data.areas is not None:
        set_areas(data.areas, data.bbox, session, data.has_all_areas)
        session.commit()
    map_file = find_map(data.bbox) if data.bbox else None
    if map_file:
        try:
            set_bike_ins(map_file, data.bbox, session)
            session.commit()
        except MapFileError as e:
            logger.warning(f"Couldn't tell how far the rides to trails are: {e}")
    return count


def seed_canonical_routes(bbox: str = DEFAULT_SEED_BBOX) -> int:
    """
    Seeds the canonical_routes table with data from OSM.
    Default bbox is roughly the San Francisco area.
    """
    with changing_trails() as connection:
        data = fetch_map_data(bbox)
        with Session(connection) as session:
            count = import_map_data(data, session)
            south, west, north, east = (float(value) for value in bbox.split(","))
            session.merge(ImportedArea(south=south, west=west, north=north, east=east))
            session.commit()
            return count


def import_sample(session: Session) -> int:
    """A few Yosemite trails and sections from a file, without the network."""
    data = json.loads(SAMPLE_FILE.read_text())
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


def seed_sample_trails() -> int:
    with changing_trails() as connection, Session(connection) as session:
        return import_sample(session)
