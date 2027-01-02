"""
Reads what an import needs from a file of OpenStreetMap's data for a whole state
(© OpenStreetMap contributors, ODbL), which app.get_map downloads from Geofabrik. It
finds the same as the questions to the Overpass server in services.osm, in the same
form, and doesn't depend on a public server that is often busy.
"""

import json
import multiprocessing
from collections import defaultdict
import logging
import subprocess
import tempfile
from concurrent.futures import ProcessPoolExecutor
from concurrent.futures.process import BrokenProcessPool
from collections.abc import Callable, Collection, Iterable, Iterator
from dataclasses import dataclass, field
from datetime import datetime
from math import cos, radians
from pathlib import Path
from typing import Any, Dict, List, Optional

import osmium
import shapely
import shapely.geometry
from shapely.geometry import LineString, Point, Polygon, box
from shapely.geometry.base import BaseGeometry

from app.services.areas import is_named_area, read_areas
from app.services.osm_lines import named_trails
from app.services.place_trails import (
    is_goal,
    near_m,
    not_on_the_way,
    place_trails,
    reach_of,
)
from app.services.trail_line import METERS_PER_DEGREE

logger = logging.getLogger(__name__)

MAPS = Path(__file__).parents[2] / "map_data"
MAP_SUFFIX = ".osm.pbf"
OUTLINE_SUFFIX = ".poly"
# What is kept of a file: everything the functions below look for
KEPT = (
    "w/highway",
    "w/hiking=yes",
    "wr/route=hiking",
    "n/highway=bus_stop,trailhead",
    "nwr/amenity=parking",
    "nwr/natural=water",
    "n/natural=peak,saddle",
    "n/mountain_pass=yes",
    "n/waterway=waterfall",
    "n/tourism=viewpoint",
    "n/information=guidepost",
    "wr/boundary=protected_area,national_park",
    "wr/leisure=nature_reserve,park",
)
ROUTES_AND_AREAS = (
    "r/route=hiking",
    "wr/boundary=protected_area,national_park",
    "wr/leisure=nature_reserve,park",
)

PATH_KINDS = ("path", "footway", "track", "steps", "bridleway")
ROAD_KINDS = (
    "trunk",
    "primary",
    "secondary",
    "tertiary",
    "unclassified",
    "residential",
    "living_street",
    "service",
)
NO_ENTRY = ("no", "private")
# Any of these closes a road to drivers, even one open to people on foot
DRIVING_TAGS = ("access", "vehicle", "motor_vehicle", "motorcar")
# How near a trail places, lakes, and parking or stops are looked for, in metres
PLACE_REACH_M = 150.0
# Trails to places are looked for in pieces this big, in degrees
TILE = 0.25
# A path that ends this near parking starts there, in metres
PARKED_M = 75.0
# In degrees, under 50 m: how far apart the spots along a parking outline are
EDGE_STEP = 0.0004
# Trails can go on to one of these: see services.last_stretch
DESTINATION_REACH_M = 300.0
WATER_REACH_M = 200.0
STOP_REACH_M = 75.0
# What is read around an area and the whole of its routes, in degrees. Paths that begin
# in the area can go on past it.
AROUND_AREA = 0.1
AROUND_ROUTES = 0.02
# The outline of that can be this rough, which makes it faster to use
ROUGHLY = 0.005

Element = Dict[str, Any]


class MapFileError(RuntimeError):
    """The file couldn't be read. The message is for whoever started the import."""


@dataclass
class FileAnswers:
    """
    The answers to the questions in services.osm. `cut_off` has the ids of routes, and
    `cut_off_areas` the names of parks, that go on past the end of the file.
    """

    routes: List[Element]
    paths: List[Element]
    context: List[Element]
    access: List[Element]
    areas: List[Element]
    cut_off: set[int] = field(default_factory=set)
    cut_off_areas: List[str] = field(default_factory=list)
    # Paths without a name. Never trails, but the way to one can go along them
    links: List[Element] = field(default_factory=list)
    # Trails along them to places that nothing else leads to: see services.place_trails
    to_places: List[Element] = field(default_factory=list)


@dataclass
class _Way:
    id: int
    tags: Dict[str, str]
    nodes: List[int]
    coords: List[tuple[float, float]]  # lon, lat
    line: Optional[BaseGeometry]


@dataclass
class _Relation:
    id: int
    tags: Dict[str, str]
    members: List[tuple[str, int, str]]  # type, id, role


@dataclass
class _Map:
    nodes: Dict[int, tuple[Dict[str, str], tuple[float, float]]]  # With tags only
    ways: Dict[int, _Way]
    relations: Dict[int, _Relation]


def _osmium(*args: str) -> None:
    done = subprocess.run(["osmium", *args], capture_output=True, text=True)
    if done.returncode:
        why = done.stderr.strip()
        if done.returncode < 0:  # Killed, and says nothing itself
            why = "osmium was stopped, probably because it ran out of memory."
        raise MapFileError(f"The map file couldn't be read: {why}")


def keep_what_is_used(downloaded: Path, map_file: Path) -> None:
    """
    Nodes get new ids, from 1 up. Osmium reserves memory for all ids up to the highest,
    which takes over 3 GB with OpenStreetMap's own. We only need them to tell where ways
    meet. Ways and relations keep theirs, which trails are known by.
    """
    with tempfile.TemporaryDirectory(dir=map_file.parent) as folder:
        used = Path(folder, "used.osm.pbf")
        _osmium("tags-filter", str(downloaded), *KEPT, "-o", str(used))
        _osmium("renumber", str(used), "-t", "node", "-O", "-o", str(map_file))


def read_outline(path: Path) -> BaseGeometry:
    """The area a file covers, from Geofabrik's .poly format."""
    added, removed, ring, is_hole = [], [], None, False
    for line in path.read_text().splitlines()[1:]:
        words = line.split()
        if words == ["END"]:
            if ring is not None:
                (removed if is_hole else added).append(Polygon(ring))
            ring = None
        elif ring is None and words:
            ring, is_hole = [], words[0].startswith("!")
        elif words:
            ring.append((float(words[0]), float(words[1])))
    return shapely.union_all(added).difference(shapely.union_all(removed))


def _box(bbox: str) -> BaseGeometry:
    south, west, north, east = (float(value) for value in bbox.split(","))
    return box(west, south, east, north)


def find_map(bbox: str) -> Optional[Path]:
    """The smallest file that has all of an area, if one was downloaded."""
    found = []
    for outline in MAPS.glob(f"*{OUTLINE_SUFFIX}"):
        map_file = outline.with_name(outline.stem + MAP_SUFFIX)
        if map_file.exists() and read_outline(outline).covers(_box(bbox)):
            found.append(map_file)
    return min(found, key=lambda path: path.stat().st_size, default=None)


def map_date(map_file: Path) -> Optional[datetime]:
    """Up to when the file has changes made to OpenStreetMap, in UTC."""
    header = osmium.io.Reader(str(map_file), osmium.osm.osm_entity_bits.NOTHING)
    try:
        at = header.header().get("osmosis_replication_timestamp")
    finally:
        header.close()
    return datetime.strptime(at, "%Y-%m-%dT%H:%M:%SZ") if at else None


def paths_named(
    path: Path, names: Collection[str]
) -> tuple[List[Element], List[Element]]:
    """
    The paths in a file that have one of the names, which are in lower case, and the
    hiking routes with the ids of their ways. For named_trails.
    """
    ways, routes = [], []
    # Named objects only. Nodes give the ways their places without being named.
    named = osmium.filter.KeyFilter("name")
    for found in osmium.FileProcessor(str(path)).with_locations().with_filter(named):
        tags = found.tags
        if found.is_relation():
            if tags.get("route") == "hiking":
                members = [
                    {"type": "way", "ref": m.ref}
                    for m in found.members
                    if m.type == "w"
                ]
                routes.append({"tags": dict(tags), "members": members})
        elif (
            found.is_way()
            and tags.get("highway") in PATH_KINDS
            and tags["name"].strip().casefold() in names
        ):
            geometry = [
                {"lon": node.lon, "lat": node.lat}
                for node in found.nodes
                if node.location.valid()
            ]
            way = {"type": "way", "id": found.id, "tags": dict(tags)}
            ways.append({**way, "geometry": geometry})
    return ways, routes


def _load(path: Path) -> _Map:
    """All but the roads, which are most of a city: see _roads_meeting."""
    found = _Map({}, {}, {})
    kinds = {"n": "node", "w": "way", "r": "relation"}
    for thing in osmium.FileProcessor(str(path), osmium.osm.RELATION):
        members = [(kinds[m.type], m.ref, m.role) for m in thing.members]
        found.relations[thing.id] = _Relation(thing.id, dict(thing.tags), members)
    in_relations = {
        ref
        for relation in found.relations.values()
        for kind, ref, _ in relation.members
        if kind == "way"
    }
    entities = osmium.osm.NODE | osmium.osm.WAY
    for thing in osmium.FileProcessor(str(path), entities).with_locations():
        if thing.is_node():
            if len(thing.tags):
                at = (thing.location.lon, thing.location.lat)
                found.nodes[thing.id] = (dict(thing.tags), at)
        elif thing.id in in_relations or _is_wanted(thing.tags):
            known = [n for n in thing.nodes if n.location.valid()]
            coords = [(n.lon, n.lat) for n in known]
            line = LineString(coords) if len(coords) > 1 else None
            nodes = [n.ref for n in known]
            found.ways[thing.id] = _Way(thing.id, dict(thing.tags), nodes, coords, line)
    return found


def _is_wanted(tags) -> bool:
    return (
        ("name" in tags and tags.get("highway") in PATH_KINDS)
        or "highway" not in tags
        or tags.get("hiking") == "yes"
        or tags.get("route") == "hiking"
        or tags.get("amenity") == "parking"
        or tags.get("natural") == "water"
        or is_named_area(tags)
    )


def ways_within(map_file: Path, areas: List[BaseGeometry]) -> Iterator[_Way]:
    """Every road and path in some small areas of a file, whether it is open or not."""
    shape = shapely.union_all(areas)
    parts = shape.geoms if shape.geom_type == "MultiPolygon" else [shape]
    whole = {"type": "Feature", "properties": {}}
    whole["geometry"] = shapely.geometry.mapping(shapely.MultiPolygon(list(parts)))
    with tempfile.TemporaryDirectory() as folder:
        outline, small = Path(folder, "areas.geojson"), Path(folder, "small.osm.pbf")
        outline.write_text(json.dumps(whole))
        _osmium("extract", "-p", str(outline), str(map_file), "-o", str(small))
        for way in osmium.FileProcessor(str(small)).with_locations():
            if way.is_way() and "highway" in way.tags:
                nodes = [n for n in way.nodes if n.location.valid()]
                coords = [(n.lon, n.lat) for n in nodes]
                if len(coords) > 1:
                    ids = [n.ref for n in nodes]
                    yield _Way(way.id, dict(way.tags), ids, coords, LineString(coords))


def hiking_routes(map_file: Path) -> List[Element]:
    """The hiking routes that a file has all of, with the tags of their ways."""
    with tempfile.TemporaryDirectory() as folder:
        small = Path(folder, "small.osm.pbf")
        _osmium("tags-filter", str(map_file), "r/route=hiking", "-o", str(small))
        data = _load(small)
    return [
        _relation(relation, data, way_tags=True)
        for relation in data.relations.values()
        if relation.tags.get("route") == "hiking" and not _is_cut_off(relation, data)
    ]


def walkable_ways(map_file: Path, bbox: str, kinds: tuple) -> List[Element]:
    """The ways of these highway kinds open to people in an area, with their nodes."""
    area, found = _box(bbox), []
    for way in osmium.FileProcessor(str(map_file)).with_locations():
        if not way.is_way() or way.tags.get("highway") not in kinds:
            continue
        if not _is_open_on_foot(way.tags):
            continue
        nodes = [(n.ref, n.lon, n.lat) for n in way.nodes if n.location.valid()]
        if len(nodes) > 1 and LineString([n[1:] for n in nodes]).intersects(area):
            found.append(
                {
                    "nodes": [ref for ref, _, _ in nodes],
                    "geometry": [{"lon": lon, "lat": lat} for _, lon, lat in nodes],
                    "tags": {"highway": way.tags.get("highway")},
                }
            )
    return found


# Of paths without a name: see is_link, is_car_track and is_pavement
LINK_TAGS = ("highway", "name", "footway", "access", "foot", *DRIVING_TAGS[1:])


def _is_open_on_foot(tags) -> bool:
    """What is said of people on foot goes before what is said of everyone."""
    foot = tags.get("foot")
    if foot in NO_ENTRY:
        return False
    return tags.get("access") not in NO_ENTRY or foot in ("yes", "designated")


def _is_unnamed_path(tags) -> bool:
    """A path without a name that is open to people."""
    is_path = tags.get("highway") in (*PATH_KINDS, "pedestrian")
    return "name" not in tags and is_path and _is_open_on_foot(tags)


def is_link(tags) -> bool:
    """Whether the way to a trail can go along it, though it has no name."""
    return "name" not in tags and (_is_unnamed_path(tags) or _is_gated_road(tags))


def is_car_track(tags) -> bool:
    """A track, or a road closed to drivers, rather than a path for walking."""
    return tags.get("highway") not in (
        "path",
        "footway",
        "steps",
        "bridleway",
        "pedestrian",
    )


def is_pavement(tags) -> bool:
    return tags.get("footway") in ("sidewalk", "crossing")


def is_walked(tags) -> bool:
    """
    Whether imports know of a way as one people can walk, and so where another way can
    leave it: a named path, a path without a name that is open, or a gated road.
    """
    is_named_path = "name" in tags and tags.get("highway") in PATH_KINDS
    return is_named_path or is_link(tags) or _is_gated_road(tags)


def _links(path: Path, area: BaseGeometry) -> tuple[List[Element], List[_Way]]:
    """
    What else the way to a trail can go along, in an area: paths without a name that
    are open to people, and roads closed to drivers. The second list is those roads.
    """
    found, gated = [], []
    for way in osmium.FileProcessor(str(path)).with_locations():
        if not way.is_way():
            continue
        is_gated = _is_gated_road(way.tags)
        if not is_gated and not _is_unnamed_path(way.tags):
            continue
        nodes = [(n.ref, (n.lon, n.lat)) for n in way.nodes if n.location.valid()]
        points = [at for _, at in nodes]
        if len(points) < 2:
            continue
        line = LineString(points)
        if not line.intersects(area):
            continue
        # Only what the ways there are told by, as there are very many of them
        tags = {key: way.tags[key] for key in LINK_TAGS if key in way.tags}
        geometry = [{"lon": lon, "lat": lat} for lon, lat in points]
        ids = [ref for ref, _ in nodes]
        found.append({"type": "way", "id": way.id, "tags": tags, "geometry": geometry})
        if is_gated:
            gated.append(_Way(way.id, tags, ids, points, line))
    return found, gated


def _roads_meeting(nodes: Collection[int], path: Path) -> List[Element]:
    """The roads people can drive on that share a node with these, without a line."""
    found = []
    for way in osmium.FileProcessor(str(path), osmium.osm.WAY):
        if _is_road(way.tags):
            refs = [n.ref for n in way.nodes]
            if any(ref in nodes for ref in refs):
                found.append(
                    {"type": "way", "id": way.id, "nodes": refs, "tags": dict(way.tags)}
                )
    return found


def _geometry(coords: Iterable[tuple[float, float]]) -> List[Dict[str, float]]:
    return [{"lat": lat, "lon": lon} for lon, lat in coords]


def _way(way: _Way) -> Element:
    return {
        "type": "way",
        "id": way.id,
        "nodes": way.nodes,
        "geometry": _geometry(way.coords),
        "tags": way.tags,
    }


def _node(id: int, tags: Dict[str, str], at: tuple[float, float]) -> Element:
    return {"type": "node", "id": id, "lat": at[1], "lon": at[0], "tags": tags}


def _relation(relation: _Relation, data: _Map, way_tags: bool = False) -> Element:
    members = []
    for kind, ref, role in relation.members:
        member = {"type": kind, "ref": ref, "role": role}
        if kind == "way" and ref in data.ways:
            way = data.ways[ref]
            member["geometry"] = _geometry(way.coords)
            if way_tags:
                member["tags"] = way.tags
        members.append(member)
    return {
        "type": "relation",
        "id": relation.id,
        "members": members,
        "tags": relation.tags,
    }


def _member_ways(relation: _Relation, data: _Map) -> List[_Way]:
    ids = (ref for kind, ref, _ in relation.members if kind == "way")
    return [data.ways[id] for id in ids if id in data.ways]


def _is_cut_off(relation: _Relation, data: _Map) -> bool:
    return any(k == "way" and ref not in data.ways for k, ref, _ in relation.members)


def _touches(relation: _Relation, data: _Map, area: BaseGeometry) -> bool:
    if any(
        way.line is not None and way.line.intersects(area)
        for way in _member_ways(relation, data)
    ):
        return True
    return any(
        kind == "node"
        and ref in data.nodes
        and area.intersects(Point(data.nodes[ref][1]))
        for kind, ref, _ in relation.members
    )


def _is_named_path(tags: Dict[str, str]) -> bool:
    return "name" in tags and tags.get("highway") in PATH_KINDS


def _is_road(tags: Dict[str, str]) -> bool:
    """Whether people can drive on it. motorcar, the narrower tag, has the last word."""
    if tags.get("highway") not in ROAD_KINDS:
        return False
    if tags.get("motorcar") == "yes":
        return True
    return not any(tags.get(key) in NO_ENTRY for key in DRIVING_TAGS)


def _is_gated_road(tags: Dict[str, str]) -> bool:
    """A road closed to drivers that people can walk, such as a fire road."""
    closed = {tags.get("access"), tags.get("foot")} & set(NO_ENTRY)
    if tags.get("highway") not in ROAD_KINDS or _is_road(tags):
        return False
    return not closed or tags.get("foot") in ("yes", "designated")


def _is_place(tags: Dict[str, str]) -> bool:
    return "name" in tags and (
        tags.get("natural") in ("peak", "saddle")
        or tags.get("mountain_pass") == "yes"
        or tags.get("waterway") == "waterfall"
        or tags.get("tourism") == "viewpoint"
        or tags.get("highway") == "trailhead"
        or tags.get("information") == "guidepost"
    )


def _reach_of(tags: Dict[str, str]) -> float:
    is_destination = (
        tags.get("waterway") == "waterfall" or tags.get("tourism") == "viewpoint"
    )
    return DESTINATION_REACH_M if is_destination else PLACE_REACH_M


def _is_named_water(tags: Dict[str, str]) -> bool:
    return "name" in tags and tags.get("natural") == "water"


def _is_open_parking(tags: Dict[str, str]) -> bool:
    return tags.get("amenity") == "parking" and tags.get("access") not in NO_ENTRY


class _Near:
    """Tells what is within some metres of any of these ways."""

    def __init__(self, ways: Iterable[_Way]):
        self.lines = [way.line for way in ways if way.line is not None]
        self.tree = shapely.STRtree(self.lines)

    def has(self, shape: BaseGeometry, reach_m: float) -> bool:
        west, south, east, north = shape.bounds
        # A degree of longitude is shortest at the end nearest to a pole
        shrink = cos(radians(max(abs(south), abs(north))))
        reach = reach_m / METERS_PER_DEGREE
        around = box(
            west - reach / shrink, south - reach, east + reach / shrink, north + reach
        )

        def in_metres(geometry: BaseGeometry) -> BaseGeometry:
            scale = (METERS_PER_DEGREE * shrink, METERS_PER_DEGREE)
            return shapely.transform(geometry, lambda points: points * scale)

        near = [self.lines[i] for i in self.tree.query(around, predicate="intersects")]
        if not near:
            return False
        return bool(
            shapely.dwithin(in_metres(shape), [in_metres(n) for n in near], reach_m)
            .any()
            .item()
        )


def _centered(
    data: _Map, wanted: Callable[[Dict[str, str]], bool], near: _Near, reach_m: float
) -> List[Element]:
    """Nodes, ways and relations near the ways, each with the middle of its bounds."""
    found = [
        _node(id, tags, at)
        for id, (tags, at) in data.nodes.items()
        if wanted(tags) and near.has(Point(at), reach_m)
    ]
    shapes = [
        ("way", way.id, way.tags, way.line)
        for way in data.ways.values()
        if way.line is not None and wanted(way.tags)
    ]
    for relation in data.relations.values():
        if wanted(relation.tags):
            lines = [way.line for way in _member_ways(relation, data) if way.line]
            if lines:
                shape = shapely.MultiLineString(lines)
                shapes.append(("relation", relation.id, relation.tags, shape))
    for kind, id, tags, shape in shapes:
        if near.has(shape, reach_m):
            west, south, east, north = shape.bounds
            center = {"lat": (south + north) / 2, "lon": (west + east) / 2}
            found.append({"type": kind, "id": id, "center": center, "tags": tags})
    return found


def _areas(data: _Map, area: BaseGeometry) -> List[Element]:
    """The parks and forests whose boundary touches the area, or that are around it."""
    found = []
    for way in data.ways.values():
        if way.line is None or not is_named_area(way.tags):
            continue
        if way.line.intersects(area) or _is_around(_way(way), way.line, area):
            found.append(_way(way))
    for relation in data.relations.values():
        lines = [w.line for w in _member_ways(relation, data) if w.line is not None]
        if not lines or not is_named_area(relation.tags):
            continue
        element = _relation(relation, data)
        if _touches(relation, data, area) or _is_around(
            element, shapely.MultiLineString(lines), area
        ):
            found.append(element)
    return found


def _is_around(element: Element, boundary: BaseGeometry, area: BaseGeometry) -> bool:
    if not box(*boundary.bounds).covers(area.centroid):
        return False
    return any(found.shape.covers(area.centroid) for found in read_areas([element]))


def _by_id(things: Iterable) -> list:
    return sorted(things, key=lambda thing: thing.id)


def trails_to_places(map_file: Path, bbox: str) -> List[Element]:
    """
    Those of an area that only paths without a name lead to, without reading the rest
    of it. See services.place_trails.
    """
    with tempfile.TemporaryDirectory() as folder:
        return _apart(_places_of_area, map_file, _box(bbox), Path(folder))[0]


def _around(area: BaseGeometry) -> BaseGeometry:
    """As far past an area as a way to a place goes. Degrees east get short up north."""
    west, south, east, north = area.bounds
    shrink = cos(radians(min(max(abs(south), abs(north)) + AROUND_AREA, 80.0)))
    return box(
        west - AROUND_AREA / shrink,
        south - AROUND_AREA,
        east + AROUND_AREA / shrink,
        north + AROUND_AREA,
    )


def open_parkings(path: Path) -> List[tuple[float, float]]:
    """
    Where cars can be left, mapped as a spot or an outline. For a small file, or one
    with little but parking in it.
    """
    lines: Dict[int, List[tuple[float, float]]] = {}
    found = []
    for thing in osmium.FileProcessor(str(path)).with_locations():
        if thing.is_way():
            lines[thing.id] = [
                (n.lon, n.lat) for n in thing.nodes if n.location.valid()
            ]
        if not _is_open_parking(thing.tags):
            continue
        if thing.is_node():
            found.append((thing.location.lon, thing.location.lat))
            continue
        if thing.is_way():
            outlines = [lines[thing.id]]
        else:
            outlines = [
                lines.get(member.ref, [])
                for member in thing.members
                if member.type == "w"
            ]
        # Spots all round it, since the middle of a big one is far from its edges.
        # Each part by itself, as there is no parking between two
        for points in outlines:
            if len(points) > 3 and points[0] == points[-1]:
                # And a spot inside, for a path that starts in a big one
                inside = shapely.Polygon(points).representative_point()
                found.append((inside.x, inside.y))
            if len(points) > 1:
                points = shapely.segmentize(LineString(points), EDGE_STEP).coords
            found += [tuple(point) for point in points]
    return found


def parkings_of(map_file: Path) -> List[tuple[float, float]]:
    """All of them in a map file, however big."""
    with tempfile.TemporaryDirectory() as folder:
        only = Path(folder, "parking.osm.pbf")
        _osmium("tags-filter", str(map_file), "nwr/amenity=parking", "-o", str(only))
        return open_parkings(only)


def _places_of_area(
    map_file: Path, area: BaseGeometry, folder: Path
) -> tuple[List[Element], Dict[int, tuple[float, float]]]:
    around = folder / "places.osm.pbf"
    _cut(map_file, _around(area), around)
    found = _to_places(around, area, folder)
    around.unlink()
    return found


def _apart(function: Callable, *args):
    """
    Run in a process of its own, so that all the memory it takes is free again before
    the rest of an area is read.
    """
    spawn = multiprocessing.get_context("spawn")
    with ProcessPoolExecutor(1, mp_context=spawn) as process:
        try:
            return process.submit(function, *args).result()
        except BrokenProcessPool:
            raise MapFileError("Reading the map was stopped, perhaps out of memory.")


def _cut(source: Path, area: BaseGeometry, target: Path) -> None:
    west, south, east, north = area.bounds
    box_of = f"{west},{south},{east},{north}"
    _osmium("extract", "-b", box_of, "--overwrite", str(source), "-o", str(target))


def _to_places(
    source: Path, area: BaseGeometry, folder: Path
) -> tuple[List[Element], Dict[int, tuple[float, float]]]:
    """
    The trails to places in an area, and the nodes of the ways they go along. A tile at
    a time, since all the paths of a city area at once take gigabytes.
    """
    goals: Dict[tuple[int, int], List[Element]] = defaultdict(list)
    west, south, east, north = area.bounds
    for node in osmium.FileProcessor(str(source), osmium.osm.NODE):
        if not len(node.tags) or not is_goal(node.tags):
            continue
        at = (node.location.lon, node.location.lat)
        if west <= at[0] <= east and south <= at[1] <= north:
            tile = (int((at[0] - west) // TILE), int((at[1] - south) // TILE))
            goals[tile].append(_node(node.id, dict(node.tags), at))

    found: List[Element] = []
    nodes: Dict[int, tuple[float, float]] = {}
    for (x, y), places in sorted(goals.items()):
        # One at a time: cutting them all at once takes far more memory
        corner = (west + x * TILE, south + y * TILE)
        tile = box(*corner, corner[0] + TILE, corner[1] + TILE)
        small = folder / "tile.osm.pbf"
        _cut(source, _around(tile), small)
        trails, link_nodes = _tile_trails(small, places)
        small.unlink()
        found += trails
        on_them = {way["ref"] for trail in trails for way in trail["members"]}
        for id in on_them:
            nodes |= link_nodes[id]
    return not_on_the_way(found), nodes


def _tile_trails(
    path: Path, places: List[Element]
) -> tuple[List[Element], Dict[int, Dict[int, tuple[float, float]]]]:
    """The trails to these places, and the nodes of each path without a name."""
    routes: Dict[int, List[str]] = defaultdict(list)
    for relation in osmium.FileProcessor(str(path), osmium.osm.RELATION):
        if relation.tags.get("route") == "hiking":
            for member in relation.members:
                if member.type == "w":
                    routes[member.ref].append(relation.tags.get("name", ""))
    links: List[Element] = []
    link_nodes: Dict[int, Dict[int, tuple[float, float]]] = {}
    named: List[Element] = []
    roads: List[List[int]] = []
    trails: List[tuple[str, LineString]] = []
    around = reach_of(places)
    entities = osmium.osm.NODE | osmium.osm.WAY
    for way in osmium.FileProcessor(str(path), entities).with_locations():
        if not way.is_way():
            continue
        if _is_road(way.tags):
            roads.append([n.ref for n in way.nodes])
            if way.id not in routes:
                continue
        # Part of a named route is a trail already, so no way to a place goes along it
        is_one = is_link(way.tags) and not any(routes.get(way.id, []))
        is_named = _is_named_path(way.tags)
        if not is_one and not is_named and way.id not in routes:
            continue
        known = [(n.ref, (n.lon, n.lat)) for n in way.nodes if n.location.valid()]
        if len(known) < 2:
            continue
        points = [at for _, at in known]
        # Not held if too far from every place, as the paths of a city are very many
        if is_one and not len(around.query(LineString(points), "intersects")):
            continue
        trails += [(name, LineString(points)) for name in routes.get(way.id, [])]
        element = {"type": "way", "id": way.id, "tags": dict(way.tags)}
        element["geometry"] = _geometry(points)
        if is_one:
            links.append(element)
            link_nodes[way.id] = dict(known)
        elif is_named:
            named.append(element)
    trails += [
        (trail["tags"]["name"], LineString(_lon_lats(way["geometry"])))
        for trail in named_trails(named, [])
        for way in trail["members"]
    ]
    crossed = {node for road in roads for node in road}
    starts = {
        at for nodes in link_nodes.values() for n, at in nodes.items() if n in crossed
    }
    if parkings := open_parkings(path):
        stops = shapely.STRtree(shapely.points(parkings))
        starts |= {
            at
            for nodes in link_nodes.values()
            for at in nodes.values()
            if near_m(stops, at, PARKED_M)
        }
    # Which are on the way to another is told once all tiles are read
    return place_trails(places, links, trails, starts, False), link_nodes


def _at(node: Element) -> tuple[float, float]:
    return node["lon"], node["lat"]


def _lon_lats(geometry: Iterable[Element]) -> List[tuple[float, float]]:
    return [_at(point) for point in geometry]


def read_map(map_file: Path, bbox: str, edge_degrees: float) -> FileAnswers:
    """
    What the import of an area needs. Routes are whole even if they go on far past it,
    except those that go on past the end of the file, which are in `cut_off`.
    """
    area = _box(bbox)
    with tempfile.TemporaryDirectory() as folder:
        big, small = Path(folder, "routes.osm.pbf"), Path(folder, "area.osm.pbf")
        to_places, place_nodes = _apart(_places_of_area, map_file, area, Path(folder))
        _osmium("tags-filter", str(map_file), *ROUTES_AND_AREAS, "-o", str(big))
        data = _load(big)
        big.unlink()
        routes = [
            relation
            for relation in _by_id(data.relations.values())
            if relation.tags.get("route") == "hiking" and _touches(relation, data, area)
        ]
        areas = _areas(data, area)
        route_ways = {
            way.id: way for relation in routes for way in _member_ways(relation, data)
        }

        # Places beside a route count along all of it
        lines = [way.line for way in route_ways.values() if way.line is not None]
        beside = shapely.buffer(shapely.simplify(lines, ROUGHLY), AROUND_ROUTES, 1)
        around = shapely.union_all([area.buffer(AROUND_AREA), *beside])
        around = around.simplify(ROUGHLY)
        outline = Path(folder, "around.geojson")
        outline.write_text(
            json.dumps(
                {"type": "Feature", "geometry": shapely.geometry.mapping(around)}
            )
        )
        _osmium(
            "extract",
            *("--polygon", str(outline), "--strategy", "smart"),
            *("--option", "types=multipolygon", str(map_file), "-o", str(small)),
        )
        local = _load(small)
        # The places where a road meets a path in the area
        named_paths = [
            way
            for way in _by_id(local.ways.values())
            if way.line is not None
            and _is_named_path(way.tags)
            and way.line.intersects(area)
        ]
        reached = {way.id: way for way in named_paths}
        reached |= {
            way.id: way
            for way in route_ways.values()
            if way.line is not None and way.line.intersects(area)
        }
        links, gated = _links(small, area.buffer(edge_degrees, join_style="mitre"))
        # A gate, where the road people drive on goes on as one they walk, is a start
        path_nodes = {
            n: at
            for way in (*reached.values(), *gated)
            for n, at in zip(way.nodes, way.coords)
        }
        # Where trails to places start is asked for like the start of any other
        path_nodes |= place_nodes
        ways_to_places = [
            _Way(way["ref"], way["tags"], [], points, LineString(points))
            for trail in to_places
            for way in trail["members"]
            for points in [_lon_lats(way["geometry"])]
        ]
        roads = _roads_meeting(path_nodes, small)

    ways = _by_id(way for way in local.ways.values() if way.line is not None)
    inside = [way for way in ways if way.line.intersects(area)]
    wider = area.buffer(edge_degrees, join_style="mitre")
    hikes = [
        way
        for way in inside
        if way.tags.get("hiking") == "yes" or way.tags.get("route") == "hiking"
    ]

    trails = {way.id: way for way in (*hikes, *named_paths)} | route_ways
    near_trails = _Near([*trails.values(), *ways_to_places])
    on_trails = {node for way in trails.values() for node in way.nodes}
    context = [
        _node(id, tags, at)
        for id, (tags, at) in sorted(local.nodes.items())
        if _is_place(tags) and near_trails.has(Point(at), _reach_of(tags))
    ]
    context += [
        _way(way)
        for way in ways
        if _is_named_path(way.tags) and not on_trails.isdisjoint(way.nodes)
    ]
    context += _centered(local, _is_named_water, near_trails, WATER_REACH_M)

    crossings = path_nodes.keys() & {node for way in roads for node in way["nodes"]}
    access = [
        _node(id, local.nodes.get(id, ({},))[0], path_nodes[id])
        for id in sorted(crossings)
    ]
    access += [road for road in roads if "name" in road["tags"]]
    near_paths = _Near([*reached.values(), *gated, *ways_to_places])
    access += _centered(local, _is_open_parking, near_paths, STOP_REACH_M)
    access += [
        _node(id, tags, at)
        for id, (tags, at) in sorted(local.nodes.items())
        if tags.get("highway") in ("bus_stop", "trailhead")
        and near_paths.has(Point(at), STOP_REACH_M)
    ]

    return FileAnswers(
        routes=[_way(way) for way in hikes]
        + [_relation(relation, data, way_tags=True) for relation in routes],
        paths=[
            _way(way)
            for way in ways
            if _is_named_path(way.tags) and way.line.intersects(wider)
        ],
        context=context,
        access=access,
        areas=areas,
        links=links,
        to_places=to_places,
        cut_off={relation.id for relation in routes if _is_cut_off(relation, data)},
        cut_off_areas=[
            area["tags"]["name"]
            for area in areas
            if area["type"] == "relation"
            and _is_cut_off(data.relations[area["id"]], data)
        ],
    )
