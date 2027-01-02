"""
Finds imported trails that start partway along another one, and the ways to get there.

OpenStreetMap names only the last part of some hikes: "Angels Landing Trail" begins two
miles up another trail. Others are real side trails, which looks the same on a map. So
an admin decides, and picks where people set out, since the nearest road isn't always it.
"""

import heapq
import logging
from collections import defaultdict
from collections.abc import Sequence
from datetime import datetime
from typing import Any, Dict, List, Optional

import numpy as np
import shapely
from geoalchemy2.shape import from_shape, to_shape
from shapely.geometry import LineString, Point
from sqlmodel import Session, delete, func, select

from app.core.config import settings
from app.models.models import (
    CanonicalRoute,
    SectionSuggestion,
    TrailApproach,
    TrailNotice,
    TrailPoint,
)
from app.services.osm_files import is_car_track, is_link, is_pavement
from app.services.renaming import rename
from app.services.sections import default_name, move_sections, trail_length
from app.services.trail_line import (
    METERS_PER_DEGREE,
    SAME_PATH_M,
    TrailLine,
    geodesic_length,
    in_metres,
)
from app.services.trail_names import name_via, without_via
from app.services.turning import made_up_names

logger = logging.getLogger(__name__)

# People can start at a road, parking or bus stop this close to a path
ACCESS_REACH_M = 75.0
# Shorter ways there don't change the hike. Nobody means a longer one.
MIN_WAY_M = 300.0
MAX_WAY_M = 16_000.0
# A trail starts at the end that is this short a walk from where people can start
MAX_WALK_TO_END_M = MIN_WAY_M
# Places to start this close together are one
SAME_START_M = 400.0
MAX_STARTS = 6
# Roads can meet paths many times, and other places are worth showing too
MAX_ON_ONE_ROAD = 2
# A way there that adds less than this much of the trail's length isn't worth asking about
MIN_MISSING_SHARE = 0.25
# A way there this long is, whatever the trail's length: a kilometre of fire road to
# the start of a long climb is part of the hike
WORTH_M = 1_000.0
# A place is called after a trailhead, parking or stop this near
NAME_REACH_M = 250.0
# A second full hike to a trail is another route only if it starts this far from the
# others, and less than this share of its way there is along one of theirs
APART_M = 1_000.0
SHARED_SHARE = 0.5
# A trail's end may have moved this far since its way there was saved
MAX_MOVE_M = 100.0
# A trail's sections must be this close to its new line
MAX_SECTION_MOVE_M = 250.0
MAX_LINE_POINTS = 500


class ApproachError(ValueError):
    """The message is shown to the admin."""

    def __init__(self, message: str, status: int = 409):
        super().__init__(message)
        self.status = status


def join_way(way_there: list, line: LineString) -> Optional[LineString]:
    """
    The way there and then the trail, or None if they don't meet any more. A line that
    has some or all of the way already gets only the rest of it.
    """
    rest = [tuple(point[:2]) for point in line.coords]
    way_there = [tuple(point[:2]) for point in way_there]
    way = TrailLine(way_there)
    latitude = way_there[0][1]
    along = in_metres(line, latitude).buffer(SAME_PATH_M)
    missing_m = in_metres(LineString(way_there), latitude).difference(along).length
    # The line should start where the part it misses ends
    joins_m = min(missing_m + SAME_PATH_M, way.length) if missing_m else 0.0
    ends = []
    for is_last, end in enumerate((rest[0], rest[-1])):
        at, away = way.locate(*end)
        off = abs(at - joins_m) + away
        if min(off, geodesic_length([way_there[-1], end])) <= MAX_MOVE_M:
            ends.append((off, is_last, at))
    if not ends:
        return None
    _, is_last, joins_at = min(ends)
    if is_last:
        rest.reverse()
    # Without the point where they meet, which the trail has too
    kept = [p for p, at in zip(way_there, way.vertices_at) if at < joins_at - 1]
    return LineString([*kept, *rest])


def with_way_back(line: LineString, way_back: list) -> Optional[LineString]:
    """The whole loop, or None if the way back doesn't fit the line any more."""
    trail = TrailLine.of(line)
    if trail.is_closed:
        return line  # The map has all of it by now
    is_lollipop = trail.shape == "lollipop"
    # A small loop at its far end makes a lollipop of one that is still open
    if (
        is_lollipop
        and trail.locate(*way_back[len(way_back) // 2][:2])[1] <= SAME_PATH_M
    ):
        return line
    for way_round in (line, line.reverse()):
        points = [tuple(point[:2]) for point in way_round.coords]
        gaps = (
            geodesic_length([points[-1], way_back[0]]),
            geodesic_length([points[0], way_back[-1]]),
        )
        if max(gaps) <= MAX_MOVE_M:
            between = [tuple(point) for point in way_back[1:-1]]
            return LineString([*points, *between, points[0]])
    return line if is_lollipop else None


class PathNetwork:
    """The paths of an area, and where they can be reached without hiking."""

    def __init__(
        self,
        paths: List[Dict[str, Any]],
        access: List[Dict[str, Any]],
        bbox: Optional[str] = None,
    ):
        """
        `paths` are OSM ways and relations with their geometry. `access` is what
        osm.fetch_access returns for the `bbox`. Without one, it counts as complete.
        """
        self.known_area = None
        if bbox:
            south, west, north, east = (float(value) for value in bbox.split(","))
            area = shapely.box(west, south, east, north)
            self.known_area = area.buffer(-MAX_WALK_TO_END_M / METERS_PER_DEGREE)
        self.links: dict[tuple, dict[tuple, tuple[float, str]]] = defaultdict(dict)
        # How long each step is on the ways without a name that are open to people. A
        # route's parts don't say which they are, but come as ways of their own too
        self.unnamed: dict[tuple, dict[tuple, float]] = defaultdict(dict)
        # The steps of those that are along a car track, or a pavement or road crossing
        self.car_tracks: set[tuple] = set()
        self.pavements: set[tuple] = set()
        for element in paths:
            tags = element.get("tags", {})
            name = tags.get("name", "")
            is_unnamed = element["type"] == "way" and is_link(tags)
            for way in element.get("members", [element]):
                points = way.get("geometry") or []
                for a, b in zip(points, points[1:]):
                    if a and b:
                        a, b = (a["lon"], a["lat"]), (b["lon"], b["lat"])
                        self._link(a, b, name)
                        if is_unnamed and a != b:
                            step, _ = self.links[a][b]
                            self.unnamed[a][b] = self.unnamed[b][a] = step
                            if is_car_track(tags):
                                self.car_tracks |= {(a, b), (b, a)}
                            if is_pavement(tags):
                                self.pavements |= {(a, b), (b, a)}

        self.roads: dict[tuple, str] = {}
        self.named, stops = [], []
        self.parkings = []  # Trailheads and parking, named or not
        road_at = {
            node: element["tags"]["name"]
            for element in access
            if element["type"] == "way"
            and "nodes" in element
            and "center" not in element
            for node in element["nodes"]
        }
        for element in access:
            if element["type"] == "way" and "center" not in element:
                continue
            tags, at = element.get("tags", {}), element.get("center", element)
            place = (at["lon"], at["lat"])
            kind = tags.get("highway") or tags.get("amenity")
            if kind in ("trailhead", "parking"):
                self.parkings.append(place)
            if tags.get("name"):
                rank = {"trailhead": 0, "parking": 1}.get(kind, 2)
                self.named.append((rank, tags["name"].strip(), place))
            if element["id"] in road_at:
                self.roads[place] = road_at[element["id"]]
            # A trailhead can be where one trail leaves another, far from any road
            if kind != "trailhead":
                stops.append(place)

        self._points = list(self.links)
        self._point_tree = shapely.STRtree([Point(p) for p in self._points])
        near_stops = (self._nearest(stop) for stop in stops)
        self.entrances = {found[0] for found in near_stops if found}
        self._entrance_tree = shapely.STRtree([Point(p) for p in self.entrances])

    def _link(self, a: tuple, b: tuple, name: str) -> None:
        if a != b:
            length = geodesic_length([a, b])
            self.links[a].setdefault(b, (length, name))
            self.links[b].setdefault(a, (length, name))

    def _nearest(self, place: tuple) -> Optional[tuple[tuple, float]]:
        """The point of a path nearest to a place, and how far it is, if it's close."""
        if not self._points:
            return None
        nearest = self._points[int(self._point_tree.nearest(Point(place)))]
        away = geodesic_length([place, nearest])
        return (nearest, away) if away <= ACCESS_REACH_M else None

    def points_near(self, place: tuple, metres: float) -> list[tuple]:
        """The points of paths this close to a place, nearest first."""
        reach = metres / METERS_PER_DEGREE / np.cos(np.radians(place[1]))
        found = self._point_tree.query(Point(place), "dwithin", reach)
        away = [
            (geodesic_length([place, p]), p)
            for p in map(self._points.__getitem__, found)
        ]
        return [point for distance, point in sorted(away) if distance <= metres]

    def _walk_to(self, end: tuple) -> Optional[float]:
        """How far it is along the paths from where people can start, if it's short."""
        found = self._nearest(end)
        queue, done = [found[::-1]] if found else [], set()
        while queue:
            so_far, point = heapq.heappop(queue)
            if point in self.entrances:
                return so_far
            if point in done:
                continue
            done.add(point)
            for other, (step, _) in self.links[point].items():
                if so_far + step <= MAX_WALK_TO_END_M:
                    heapq.heappush(queue, (so_far + step, other))
        return None

    def can_start_at(self, end: tuple) -> bool:
        """Whether people can get to this end of a trail without hiking there."""
        return self._walk_to(end) is not None

    def starts_at_wrong_end(self, line: LineString) -> bool:
        """
        Whether people reach the line's last point but not its first. Not said of loops,
        nor where we don't know what is around both ends. A path to a loop starts with
        the path: where the loop closes is often a short walk too, but only along it.
        """
        ends = [tuple(line.coords[i][:2]) for i in (0, -1)]
        trail = TrailLine.of(line)
        if not trail.is_one_way or (
            self.known_area
            and not all(self.known_area.contains(Point(end)) for end in ends)
        ):
            return False
        first, last = (self._walk_to(end) for end in ends)
        if last is None or first is None:
            return last is not None
        return trail.starts_with_loop and last < first

    def starts_of(self, line: LineString) -> list[dict]:
        """The ends of a line that people can reach, and what is there if it has a name."""
        ends = dict.fromkeys(tuple(line.coords[i][:2]) for i in (0, -1))
        return [
            {"at": list(end), "name": self._name_of(end)}
            for end in ends
            if self._walk_to(end) is not None
        ]

    def can_start_on(self, line: LineString) -> bool:
        """Whether people can get onto a trail itself without hiking there."""
        reach = ACCESS_REACH_M / METERS_PER_DEGREE
        near = self._entrance_tree.query(line, "dwithin", reach)
        return len(near) > 0

    def ways_to(self, line: LineString) -> list[dict]:
        """
        The shortest way to a trail's nearer end from each place people can start,
        nearest first. Each ends where the trail does.
        """
        coords = [tuple(point[:2]) for point in line.coords]
        ends = {coords[0], coords[-1]}
        its_own = set(coords) - ends
        length = {end: 0.0 for end in ends}
        came_from: dict[tuple, tuple] = {}
        queue = [(0.0, end) for end in sorted(ends)]
        done, found = set(), []
        times_on = defaultdict(int)
        while queue and len(found) < MAX_STARTS:
            so_far, point = heapq.heappop(queue)
            if point in done:
                continue
            done.add(point)
            if point in self.entrances and all(
                geodesic_length([point, way["line"][0]]) > SAME_START_M for way in found
            ):
                way = self._way_from(point, so_far, came_from)
                times_on[way["start"]] += 1
                if times_on[way["start"]] <= MAX_ON_ONE_ROAD:
                    found.append(way)
            for other, (step, _) in self.links[point].items():
                further = so_far + step
                if other in its_own or further > MAX_WAY_M:
                    continue
                if further < length.get(other, float("inf")):
                    length[other] = further
                    came_from[other] = point
                    heapq.heappush(queue, (further, other))
        return found

    def _way_from(self, start: tuple, length_m: float, came_from: dict) -> dict:
        line, along = [start], defaultdict(float)
        while line[-1] in came_from:
            here, there = line[-1], came_from[line[-1]]
            step, name = self.links[here][there]
            along[name] += step
            line.append(there)
        along.pop("", None)
        via = max(along, key=along.get) if along else None
        return {
            "start": self._name_of(start) or self.roads.get(start) or "Unnamed road",
            "via": via,
            "length_m": round(length_m, 1),
            "line": [list(point) for point in line],
            "parked": self._is_parking(start),
        }

    def _is_parking(self, place: tuple) -> bool:
        """Whether a parking area or trailhead is here."""
        return any(
            geodesic_length([place, other]) <= NAME_REACH_M
            for other in self.parkings
            if abs(place[1] - other[1]) < 0.005 and abs(place[0] - other[0]) < 0.01
        )

    def _name_of(self, place: tuple) -> Optional[str]:
        near = [
            (rank, geodesic_length([place, other]), name)
            for rank, name, other in self.named
            if abs(place[1] - other[1]) < 0.005 and abs(place[0] - other[0]) < 0.01
        ]
        near = [found for found in near if found[1] <= NAME_REACH_M]
        return min(near)[2] if near else None


def suggest_approach(
    route: CanonicalRoute, line: LineString, network: PathNetwork, session: Session
) -> None:
    """
    Asks an admin about a trail nobody can start on, unless one has decided already.
    `line` is the trail as it is in OSM.
    """
    known = session.get(TrailApproach, route.id)
    if known and known.status != "pending":
        return
    ways = []
    # A loop starts wherever it is reached, so it has no end to add the way to
    if line.coords[0] != line.coords[-1] and not network.can_start_on(line):
        ways = network.ways_to(line)
    missing = ways[0]["length_m"] if ways else 0.0
    share = missing / TrailLine.of(line).length
    is_worth_it = missing >= WORTH_M or share >= MIN_MISSING_SHARE
    if missing >= MIN_WAY_M and is_worth_it:
        known = known or TrailApproach(route_id=route.id, missing_share=share)
        known.ways, known.missing_share = ways, share
        session.add(known)
    elif known:
        session.delete(known)


def waiting_approaches(limit: int, session: Session, name: str = "") -> dict:
    """Trails that wait for an answer, most incomplete first, and how many there are."""
    waiting = [TrailApproach.status == "pending"]
    if name:
        named = select(CanonicalRoute.id).where(
            CanonicalRoute.name.icontains(name, autoescape=True)
        )
        waiting.append(TrailApproach.route_id.in_(named))
    found = session.exec(
        select(TrailApproach, CanonicalRoute)
        .join(CanonicalRoute, CanonicalRoute.id == TrailApproach.route_id)
        .where(*waiting)
        .order_by(TrailApproach.missing_share.desc(), TrailApproach.route_id)
        .limit(limit)
    ).all()
    items = []
    for approach, route in found:
        line = to_shape(route.geometry)
        starts = []
        for way in approach.ways:
            whole = join_way(way["line"], line)
            if whole is None:
                continue
            trail = TrailLine.of(whole)
            starts.append(
                {
                    "at": way["line"][0],
                    "name": way["start"],
                    "via": way["via"],
                    "trail_name": name_via(route.name, way),
                    "way_m": way["length_m"],
                    "length_m": trail.length,
                    "line": trail.simplified(MAX_LINE_POINTS),
                }
            )
        items.append(
            {
                "route_id": route.id,
                "name": route.name,
                "length_m": trail_length(route),
                "line": TrailLine.of(line).simplified(MAX_LINE_POINTS),
                "starts": starts,
            }
        )
    total = session.exec(select(func.count(TrailApproach.route_id)).where(*waiting))
    return {"total": total.one(), "items": items}


def _lock_pending(
    route_id: int, session: Session
) -> tuple[TrailApproach, CanonicalRoute]:
    """
    A waiting trail and its question. The trail is locked first, as in an import, or the
    two could each wait for what the other has locked.
    """
    route = session.exec(
        select(CanonicalRoute)
        .where(CanonicalRoute.id == route_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).first()
    approach = session.exec(
        select(TrailApproach)
        .where(TrailApproach.route_id == route_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).first()
    if not approach:
        raise ApproachError("This trail isn't waiting for an answer.", 404)
    if approach.status != "pending":
        raise ApproachError("This trail was already answered.")
    return approach, route


def keep_as_is(route_id: int, session: Session, name: Optional[str] = None) -> None:
    """The trail is a side trail. Later imports don't ask again."""
    approach, route = _lock_pending(route_id, session)
    rename(route, name, session)
    approach.status, approach.ways = "kept", []
    approach.decided_at = datetime.utcnow()
    session.commit()


def _add_trail(trail: CanonicalRoute, way: dict, name: str, session: Session) -> None:
    """
    Another trail to the same place, from another start. It has its own ratings and
    hikes. An import doesn't update it, since OpenStreetMap has no entry for it.
    """
    line = join_way(way["line"], to_shape(trail.geometry))
    old, new = TrailLine.of(trail.geometry), TrailLine.of(line)
    added = CanonicalRoute(
        name=name,
        geometry=from_shape(line, srid=4326),
        length_m=new.length,
        area=trail.area,
        aliases=trail.aliases,
        description=trail.description,
        description_source=trail.description_source,
        images=trail.images,
        difficulty_rating=trail.difficulty_rating,
        rating_sigma=settings.RANKING_INITIAL_SIGMA,
        is_inactive=trail.is_inactive,
    )
    session.add(added)
    session.flush()
    is_turned = not old.points[-1].tolist() == new.points[-1].tolist()
    for point in session.exec(
        select(TrailPoint).where(TrailPoint.route_id == trail.id)
    ).all():
        along = old.length - point.distance_m if is_turned else point.distance_m
        session.add(
            TrailPoint(
                route_id=added.id,
                name=point.name,
                kind=point.kind,
                distance_m=new.length - old.length + along,
            )
        )
    # Permits and closures hold however people get there
    for notice in session.exec(
        select(TrailNotice).where(
            TrailNotice.route_id == trail.id, TrailNotice.ended_at.is_(None)
        )
    ).all():
        fields = notice.model_dump(exclude={"id", "route_id"})
        session.add(TrailNotice(route_id=added.id, **fields))
    session.add(
        TrailApproach(
            route_id=added.id,
            status="joined",
            ways=[way],
            missing_share=0,
            decided_at=datetime.utcnow(),
        )
    )


def _names(name: str, ways: list[dict]) -> list[str]:
    """What to call the trail from each of these starts, so that no two are alike."""
    names: list[str] = []
    for way in ways:
        found = name_via(name, way)
        if found in names and way.get("start") != way.get("via"):
            found = f"{found} from {way['start']}"
        if found in names:
            found = f"{found} ({len(names) + 1})"
        names.append(found)
    return names


def start_at(
    route_id: int,
    at: tuple[float, float],
    session: Session,
    also: Sequence[tuple[float, float]] = (),
    given: Sequence[Optional[str]] = (),
) -> float:
    """
    Makes the trail start at one of the suggested places, and returns its new length.
    Its name then says which way it goes, unless one is `given` for that start, in the
    order of `at` and `also`. Its hikes and ratings stay, and later imports add the
    same way there. Each of the `also` starts becomes a trail of its own.
    """
    approach, route = _lock_pending(route_id, session)
    by_start = {tuple(way["line"][0]): way for way in approach.ways}
    starts = list(dict.fromkeys([at, *also]))
    if any(start not in by_start for start in starts):
        # Imported again since the admin's page was loaded
        raise ApproachError("The places to start have changed. Please pick again.")
    way, *others = (by_start[start] for start in starts)
    lines = [join_way(w["line"], to_shape(route.geometry)) for w in (way, *others)]
    line = lines[0]
    if any(found is None for found in lines):
        raise ApproachError("The trail has moved. Please import it again.")
    old, new = TrailLine.of(route.geometry), TrailLine.of(line)
    ours = made_up_names(route, session)
    if ours is None:
        raise ApproachError(
            "This trail can't get another start: a section's name or a notice has a "
            "mile marker."
        )
    if not move_sections(route, new, MAX_SECTION_MOVE_M, session):
        raise ApproachError("This trail has sections that the new line doesn't pass.")
    chosen = dict(zip([at, *also], given))
    name, *names = _names(route.name, [way, *others])
    names = [chosen.get(start) or made for start, made in zip(starts[1:], names)]
    for other, its_name in zip(others, names):  # From the line as it still is
        _add_trail(route, other, its_name, session)
    is_turned = not old.points[-1].tolist() == new.points[-1].tolist()
    points = select(TrailPoint).where(TrailPoint.route_id == route_id)
    for point in session.exec(points).all():
        along = old.length - point.distance_m if is_turned else point.distance_m
        point.distance_m = new.length - old.length + along
    route.geometry = from_shape(line, srid=4326)
    route.length_m = new.length
    route.name = name
    session.flush()
    for section in ours:
        section.name = default_name(route, section.start_m, section.end_m, session)
    rename(route, chosen.get(starts[0]), session)
    approach.status, approach.ways = "joined", [way]
    approach.decided_at = datetime.utcnow()
    session.commit()
    # Suggested parts are measured from the old start, and hikes that matched nothing
    # can be on the way there. After the commit, so they are found on the new line.
    session.exec(delete(SectionSuggestion))
    session.commit()
    return new.length


def add_full_hikes(session: Session, dry_run: bool = False) -> list[str]:
    """
    For a waiting trail that can be reached from named parking or trailheads, adds the
    whole hike from each of them as a trail of its own. The short one stays as it is.
    The rest still wait for an admin. Returns the names of those added.
    """
    waiting = session.exec(
        select(TrailApproach.route_id)
        .where(TrailApproach.status == "pending")
        .order_by(TrailApproach.route_id)
    ).all()
    added: list[str] = []
    for route_id in waiting:
        approach = session.get(TrailApproach, route_id)
        route = session.get(CanonicalRoute, route_id)
        ways = [w for w in approach.ways if w.get("parked")] if approach else []
        if not ways or not route:
            continue
        line = to_shape(route.geometry)
        hikes: list[tuple[dict, str]] = []
        for way in ways:
            whole = join_way(way["line"], line)
            base = name_via(route.name, way)
            if whole is None or base == route.name:
                continue
            if TrailLine.of(whole).length - TrailLine.of(line).length < MIN_WAY_M:
                continue  # Most of the way there is on the trail already
            if _has_hike_from(way, route, session) or any(
                is_same_route(way["line"], other["line"]) for other, _ in hikes
            ):
                continue
            taken = {name for _, name in hikes}
            name = base if base not in taken else f"{base} from {way['start']}"
            if name not in taken:
                hikes.append((way, name))
        if not hikes:
            continue
        added += [name for _, name in hikes]
        if dry_run:
            continue
        approach, route = _lock_pending(route_id, session)
        for way, name in hikes:
            _add_trail(route, way, name, session)
        approach.status, approach.ways = "kept", []
        approach.decided_at = datetime.utcnow()
        session.commit()
    return added


def is_same_route(way: list, other: list) -> bool:
    """Whether a way there starts near another one, or mostly goes along it."""
    if geodesic_length([way[0], other[0]]) < APART_M:
        return True
    latitude = way[0][1]
    mine = in_metres(LineString(way), latitude)
    theirs = in_metres(LineString(other), latitude).buffer(SAME_PATH_M)
    return mine.intersection(theirs).length >= SHARED_SHARE * mine.length


def _has_hike_from(way: dict, route: CanonicalRoute, session: Session) -> bool:
    """Whether a full hike by this route was added before."""
    named = select(CanonicalRoute).where(
        CanonicalRoute.name.startswith(
            f"{without_via(route.name)} via ", autoescape=True
        ),
        CanonicalRoute.area == route.area,
    )
    for other in session.exec(named).all():
        line = [point[:2] for point in to_shape(other.geometry).coords]
        # Its line starts at the trailhead, whichever end that is
        ends = (line, line[::-1])
        if any(is_same_route(way["line"], end) for end in ends):
            return True
    return False
