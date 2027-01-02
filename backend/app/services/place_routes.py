"""
Adds the ways to peaks, viewpoints and waterfalls that no trail in the catalogue takes,
as services.router finds them: "Three Fingers via Saddle Lake/Meadow Mountain Trail".
"""

import logging
import math
import tempfile
from collections import defaultdict
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path

import osmium
import shapely
from geoalchemy2.shape import from_shape, to_shape
from shapely.geometry import LineString, Point
from sqlmodel import Session, func, select

from app.core.config import settings
from app.models.models import CanonicalRoute, TrailPoint
from app.services import osm_files, router
from app.services.place_hikes import Goal, _goals
from app.services.trail_line import SAME_PATH_M, TrailLine, in_metres

logger = logging.getLogger(__name__)

# Degrees: places are done this many at a time, with the ways this far around them
TILE = 0.125
AROUND = 0.15
# A place this near a trail is reached by it, in metres
AT_M = 90.0
# A way mostly along a trail that reaches the place is that trail's way
COVERED = 0.6
# Shorter ways aren't hikes
MIN_M = 400.0
# A way with less of it on named paths than this is a guess, unless it is a long one
NAMED_SHARE = 0.25
REMOTE_M = 5_000.0


@dataclass
class Found:
    goal: Goal
    route: router.Route
    name: str
    passes: list[tuple[Goal, float]]  # Other places along it, and how far along


def _ways(map_file: Path) -> Iterator[tuple[dict, list]]:
    entities = osmium.osm.NODE | osmium.osm.WAY
    for way in osmium.FileProcessor(str(map_file), entities).with_locations():
        if way.is_way() and "highway" in way.tags:
            points = [
                (n.location.lon, n.location.lat)
                for n in way.nodes
                if n.location.valid()
            ]
            yield dict(way.tags), points


def network_around(map_file: Path, west, south, east, north) -> router.Network:
    with tempfile.TemporaryDirectory() as folder:
        small = Path(folder, "small.osm.pbf")
        box = f"{west},{south},{east},{north}"
        osm_files._osmium("extract", "-b", box, str(map_file), "-o", str(small))
        return router.network(_ways(small), osm_files.parkings_of(small))


def name_of(goal: Goal, route: router.Route) -> str:
    via = route.via
    if not via:
        return f"{goal.name} Trail"
    plain = goal.name.casefold()
    return via if plain in via.casefold() else f"{goal.name} via {via}"


def is_believable(route: router.Route) -> bool:
    named = sum(route.names.values())
    length = route.walk_m
    return length >= MIN_M and (named >= NAMED_SHARE * length or length >= REMOTE_M)


def is_covered(route: router.Route, lines: Sequence[LineString]) -> bool:
    """Whether one of these trails goes where most of this way does."""
    latitude = route.points[0][1]
    new = in_metres(LineString(route.points), latitude)
    return any(
        new.intersection(in_metres(line, latitude).buffer(SAME_PATH_M)).length
        >= COVERED * new.length
        for line in lines
    )


def _passed(route: router.Route, goals: Sequence[Goal], but: Goal) -> list:
    """The other places along a way, and how far along it each is, in metres."""
    # Flattened, so that a way that turns is measured alike east and north
    scale = math.cos(math.radians(but.at[1]))
    line = LineString([(x * scale, y) for x, y in route.points])
    length = TrailLine.of(LineString(route.points)).length
    reach = AT_M / 111_320 * 1.1
    found = []
    for goal in goals:
        point = Point(goal.at[0] * scale, goal.at[1])
        if goal is not but and line.distance(point) <= reach:
            found.append((goal, line.project(point) / line.length * length))
    return found


def find_routes(map_file: Path, bbox: str, session: Session) -> list[Found]:
    """The ways to the places in a box that no trail takes yet."""
    south, west, north, east = (float(value) for value in bbox.split(","))
    goals = _goals(map_file)
    tiles: dict[tuple[int, int], list[Goal]] = defaultdict(list)
    for goal in goals:
        lon, lat = goal.at
        if west <= lon < east and south <= lat < north:
            tiles[(math.floor(lon / TILE), math.floor(lat / TILE))].append(goal)
    found: list[Found] = []
    for (x, y), here in sorted(tiles.items()):
        around = (
            x * TILE - AROUND,
            y * TILE - AROUND,
            (x + 1) * TILE + AROUND,
            (y + 1) * TILE + AROUND,
        )
        rows = session.exec(
            select(CanonicalRoute.geometry).where(
                CanonicalRoute.parent_id.is_(None),
                # Hidden ones count too, so that one hidden isn't added again
                func.ST_Intersects(
                    CanonicalRoute.geometry, func.ST_MakeEnvelope(*around, 4326)
                ),
            )
        ).all()
        lines = [to_shape(row) for row in rows]
        tree = shapely.STRtree(lines)
        network = network_around(map_file, *around)
        nearby = [
            g
            for g in goals
            if around[0] <= g.at[0] <= around[2] and around[1] <= g.at[1] <= around[3]
        ]
        for goal in here:
            routes = [r for r in router.routes_to(network, goal.at) if is_believable(r)]
            if not routes:
                continue
            reach = AT_M / (111_320 * math.cos(math.radians(goal.at[1])))
            there = [
                lines[i] for i in tree.query(Point(goal.at), "dwithin", distance=reach)
            ]
            named: set[str] = set()
            for route in routes:
                name = name_of(goal, route)
                # One of a name, and a walk up a road only if it is the one way
                if name in named or (named and route.via.endswith("Road")):
                    continue
                named.add(name)
                # A place can be mapped twice, as a peak and as a viewpoint
                taken = [
                    f.route
                    for f in found
                    if any(router.metres(p, goal.at) <= AT_M for p in f.route.points)
                ]
                if is_covered(route, there) or any(
                    is_covered(route, [LineString(r.points)]) for r in taken
                ):
                    continue
                found.append(Found(goal, route, name, _passed(route, nearby, goal)))
    return found


def save(new: Found, session: Session) -> None:
    line = LineString(new.route.points)
    length = TrailLine.of(line).length
    added = CanonicalRoute(
        name=new.name,
        geometry=from_shape(line, srid=4326),
        length_m=length,
        bike_in_m=round(new.route.ride_m) if new.route.ride_m else None,
        rating_sigma=settings.RANKING_INITIAL_SIGMA,
    )
    session.add(added)
    session.flush()
    for goal, along in [*new.passes, (new.goal, length)]:
        session.add(
            TrailPoint(
                route_id=added.id, name=goal.name, kind=goal.kind, distance_m=along
            )
        )
