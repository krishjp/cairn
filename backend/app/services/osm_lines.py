"""Turns the ways of an OSM route relation into one continuous line."""

import logging
from collections import defaultdict
from itertools import combinations
from typing import Optional

import shapely

from app.services.trail_line import GEOD, geodesic_length
from app.services.trail_names import have_same_name, name_key, trail_number

logger = logging.getLogger(__name__)

Point = tuple[float, float]
Line = list[Point]

# Members with other roles ("alternative", "approach", "excursion"...) aren't the trail.
MAIN_ROLES = {"", "main", "forward", "backward"}
# Mapping gaps up to this are bridged with a straight line, never longer ones.
MAX_GAP_M = 100.0
# Finding the longest route through a branching trail is exponential, so stop here.
MAX_SEARCH_STEPS = 50_000
# Ways with the same name this close are one trail, about MAX_GAP_M in degrees
SAME_TRAIL_DEGREES = 0.001
# Pieces that are this much beside each other don't go on from one another
MAX_BESIDE_SHARE = 0.5
# About a metre
ON_LINE_DEGREES = 0.00001
# Named paths shorter than this aren't worth a page of their own
MIN_TRAIL_M = 400.0


def _distance(a: Point, b: Point) -> float:
    return 0.0 if a == b else GEOD.inv(*a, *b)[2]


def main_ways(relation: dict) -> list[Line]:
    """The geometry of the relation's main members, without repeats."""
    ways, seen = [], set()
    for member in relation.get("members", []):
        if member["type"] != "way" or member.get("role", "") not in MAIN_ROLES:
            continue
        # Overpass sends null for points outside a clipped area
        line = [(p["lon"], p["lat"]) for p in member.get("geometry", []) if p]
        key = min(tuple(line), tuple(reversed(line)))
        if len(line) > 1 and key not in seen:
            seen.add(key)
            ways.append(line)
    return ways


def join_ways(ways: list[Line]) -> Line:
    """
    Join ways, in any order and direction, into one line without long jumps.
    If they don't all connect, or they branch, this is the longest route through them.
    """
    if not ways:
        return []
    line = _join_in_order(ways)
    if line is None:
        line = max(
            (_longest_route(part) for part in _connected_parts(_split_edges(ways))),
            key=geodesic_length,
        )
        line = _start_like(line, ways[0])
    return line


def _join_in_order(ways: list[Line]) -> Optional[Line]:
    """
    The common case: members listed in walking order, some of them reversed. Not if one
    starts from a place the line has passed: going back there from its end isn't a gap.
    """
    if len(ways) == 1:
        return list(ways[0])
    for first in (ways[0], ways[0][::-1]):
        line, passed = list(first), set(first)
        for way in ways[1:]:
            to_start, to_end = _distance(line[-1], way[0]), _distance(line[-1], way[-1])
            if min(to_start, to_end) > MAX_GAP_M:
                break
            way = way if to_start <= to_end else way[::-1]
            if way[0] != line[-1] and way[0] in passed:
                break
            passed.update(way)
            line.extend(way[1:] if way[0] == line[-1] else way)
        else:
            return line
    return None


def _split_edges(ways: list[Line]) -> list[Line]:
    """Cut the ways wherever they meet, since OSM ways can cross in their middle."""
    uses = defaultdict(int)
    for way in ways:
        for point in way:
            uses[point] += 1
    edges, seen = [], set()
    for way in ways:
        start = 0
        for i in range(1, len(way)):
            if i == len(way) - 1 or uses[way[i]] > 1:
                edge = way[start : i + 1]
                key = min(tuple(edge), tuple(reversed(edge)))
                if key not in seen:
                    seen.add(key)
                    edges.append(edge)
                start = i
    return edges


def _connected_parts(edges: list[Line]) -> list[list[Line]]:
    """Group edges that connect, after bridging small gaps at dead ends."""
    parent: dict[Point, Point] = {}

    def root(p: Point) -> Point:
        parent.setdefault(p, p)
        while parent[p] != p:
            parent[p] = parent[parent[p]]
            p = parent[p]
        return p

    degree = defaultdict(int)
    for edge in edges:
        for end in (edge[0], edge[-1]):
            degree[end] += 1
        parent[root(edge[0])] = root(edge[-1])

    gaps = sorted(
        (distance, a, b)
        for a, b in combinations(degree, 2)
        if 1 in (degree[a], degree[b])
        and root(a) != root(b)
        and abs(a[1] - b[1]) < 0.002  # Skip the slow distance for faraway pairs
        and (distance := _distance(a, b)) <= MAX_GAP_M
    )
    edges = list(edges)
    for _, a, b in gaps:
        if root(a) != root(b):
            parent[root(a)] = root(b)
            edges.append([a, b])

    parts = defaultdict(list)
    for edge in edges:
        parts[root(edge[0])].append(edge)
    return list(parts.values())


def _merge_chains(edges: list[Line]) -> list[Line]:
    """Join edges at points where exactly two meet, leaving only real junctions."""
    edges = dict(enumerate(edges))
    ends = defaultdict(set)
    for i, edge in edges.items():
        ends[edge[0]].add(i)
        ends[edge[-1]].add(i)
    for point in list(ends):
        if len(ends[point]) != 2:
            continue
        i, j = ends[point]
        a, b = edges[i], edges[j]
        if a[0] == a[-1] or b[0] == b[-1]:
            continue  # A loop that starts here
        a = a if a[-1] == point else a[::-1]
        b = b if b[0] == point else b[::-1]
        edges[i] = a + b[1:]
        del edges[j], ends[point]
        ends[b[-1]].discard(j)
        ends[b[-1]].add(i)
    return list(edges.values())


def _longest_route(edges: list[Line]) -> Line:
    """The longest route that uses no edge twice. Loops may pass a junction again."""
    edges = _merge_chains(edges)
    if len(edges) == 1:
        return edges[0]
    lengths = [geodesic_length(edge) for edge in edges]
    total = sum(lengths)
    at = defaultdict(list)
    for i, edge in enumerate(edges):
        at[edge[0]].append(i)
        if edge[-1] != edge[0]:
            at[edge[-1]].append(i)
    for choices in at.values():
        choices.sort(key=lambda i: -lengths[i])

    # Dead ends first: a trail's real start is usually one of them
    starts = sorted(at, key=lambda p: (len(at[p]), p))
    best, best_length = (starts[0], ()), 0.0
    budget = max(MAX_SEARCH_STEPS // len(starts), 100)
    for start in starts:
        steps = 0
        stack = [(start, 0.0, ())]
        while stack and steps < budget:
            steps += 1
            point, length, path = stack.pop()
            if length > best_length:
                best, best_length = (start, path), length
            for i in reversed(at[point]):
                if i not in path:
                    edge = edges[i]
                    end = edge[-1] if edge[0] == point else edge[0]
                    stack.append((end, length + lengths[i], (*path, i)))
        if best_length >= total - 0.01:
            break

    point, path = best
    line = [point]
    for i in path:
        edge = edges[i] if edges[i][0] == line[-1] else edges[i][::-1]
        line.extend(edge[1:])
    return line


def _start_like(line: Line, first_way: Line) -> Line:
    """Start where the relation's first member does, so imports are repeatable."""
    if line[0] == line[-1]:
        for point in first_way:
            if point in line:
                i = line.index(point)
                return line[i:-1] + line[: i + 1]
        return line
    first = first_way[len(first_way) // 2]
    return (
        line if _distance(line[0], first) <= _distance(line[-1], first) else line[::-1]
    )


def join_pieces(line: Line, other: Line) -> Optional[Line]:
    """
    Two pieces of a trail as one line, if one goes on where the other ends. None if they
    branch, or run beside each other, so that a part of one would be lost or hiked twice.
    """
    # Flat at its ends, where the other one goes on
    near = shapely.LineString(line).buffer(SAME_TRAIL_DEGREES, cap_style="flat")
    beside = shapely.LineString(other)
    if beside.intersection(near).length > MAX_BESIDE_SHARE * beside.length:
        return None
    whole = join_ways([line, other])
    return whole if _has_all(whole, [line, other]) else None


def _has_all(whole: Line, parts: list[Line]) -> bool:
    """Whether lines are in a longer one, which can be long and still miss an end."""
    near = shapely.LineString(whole).buffer(ON_LINE_DEGREES)
    return (
        all(
            shapely.LineString(part).difference(near).length <= ON_LINE_DEGREES
            for part in parts
        )
        and geodesic_length(whole) >= sum(map(geodesic_length, parts)) - 1
    )


def is_one_name(names: list[str]) -> bool:
    """Whether names can all be of one trail. #1 and #2 can't, whatever else is there."""
    return all(have_same_name(a, b) for a, b in combinations(names, 2))


def is_closed(tags: dict) -> bool:
    """Whether hikers may not use it. What is said of them counts before the rest."""
    foot = tags.get("foot")
    if foot in ("yes", "designated", "permissive", "permit"):
        return False
    return "no" in (foot, tags.get("access")) or "private" in (foot, tags.get("access"))


def named_trails(
    ways: list[dict], relations: list[dict], closed: bool = False
) -> list[dict]:
    """
    Trails that OSM has only as paths with a name, in any number of pieces. Each is
    returned as a relation of its ways, with minus the lowest way's id as its own, so
    it can't be taken for a real relation. Left out if a hiking route of that name, in
    any spelling, has the same ways. Those closed to the public are only returned with
    `closed`, alone.
    """
    routes_of = defaultdict(set)
    for relation in relations:
        for member in relation.get("members", []):
            if member.get("type") == "way" and "ref" in member:
                routes_of[member["ref"]].add(_names(relation.get("tags", {})))
    by_name = defaultdict(dict)
    for way in ways:
        tags = way.get("tags", {})
        name = tags.get("name", "").strip()
        points = [(p["lon"], p["lat"]) for p in way.get("geometry", []) if p]
        is_street = tags.get("footway") in ("sidewalk", "crossing")
        if name and len(points) > 1 and not is_street and is_closed(tags) == closed:
            by_name[name.casefold()][way["id"]] = (way, shapely.LineString(points))

    groups = []
    for name, found in by_name.items():
        # Different trails can share a name, so only nearby ways belong together
        ids = sorted(found)
        lines = [found[id][1] for id in ids]
        tree = shapely.STRtree(lines)
        left = set(range(len(ids)))
        while left:
            group, pending = set(), [min(left)]
            while pending:
                i = pending.pop()
                if i in left:
                    left.discard(i)
                    group.add(i)
                    near = tree.query(lines[i], "dwithin", SAME_TRAIL_DEGREES)
                    pending.extend(near.tolist())
            members = [found[ids[i]][0] for i in sorted(group)]
            if any(
                route[0] and is_one_name([*route, *_names(way["tags"])])
                for way in members
                for route in routes_of[way["id"]]
            ):
                continue
            groups.append(members)
    return [
        {
            "type": "relation",
            "id": -members[0]["id"],
            "tags": members[0]["tags"],
            "members": [_member(way) for way in members],
        }
        for members in _with_other_spellings(groups)
        if sum(geodesic_length(_points(way)) for way in members) >= MIN_TRAIL_M
    ]


def _names(tags: dict) -> tuple[str, ...]:
    """A trail's name, and the same with a number if it has that as another name."""
    name = tags.get("name", "").strip()
    others = (other.strip() for other in tags.get("alt_name", "").split(";"))
    return name, *(
        other
        for other in others
        if trail_number(other) and name_key(other) == name_key(name)
    )


def _points(way: dict) -> Line:
    return [(p["lon"], p["lat"]) for p in way["geometry"] if p]


def _member(way: dict) -> dict:
    kept = {"tags": way["tags"], "geometry": way["geometry"]}
    return {"type": "way", "ref": way["id"], "role": "", **kept}


def _names_of(ways: list[dict]) -> list[str]:
    """The first is the name of the first way."""
    return list(dict.fromkeys(name for way in ways for name in _names(way["tags"])))


def _with_other_spellings(groups: list[list[dict]]) -> list[list[dict]]:
    """
    Puts "Stewart" and "Stewart Trail" together where one goes on from the other. Named
    after the longest. Each group is the ways of one trail, by id.
    """
    by_key = defaultdict(list)
    for members in groups:
        by_key[name_key(members[0]["tags"]["name"])].append(members)
    done = []
    for found in by_key.values():
        if (
            len({members[0]["tags"]["name"].strip().casefold() for members in found})
            < 2
        ):
            done += found
            continue
        pieces = [(join_ways([_points(w) for w in ways]), ways) for ways in found]
        pieces.sort(key=lambda piece: -geodesic_length(piece[0]))
        while pieces:
            line, ways = pieces.pop(0)
            names, parts, i = _names_of(ways), [line], 0
            title = names[0]
            ways = list(ways)
            while i < len(pieces):
                other, more = pieces[i]
                theirs = _names_of(more)
                whole = is_one_name([*names, *theirs]) and join_pieces(line, other)
                if whole:  # Their branches can make another way through the longest
                    by_id = sorted([*ways, *more], key=lambda way: way["id"])
                    every = join_ways([_points(way) for way in by_id])
                    if not _has_all(every, [*parts, other]):
                        whole = None
                if whole:
                    line, i = whole, 0
                    parts.append(other)
                    ways += more
                    names += theirs
                    pieces.remove((other, more))
                else:
                    i += 1
            ways.sort(key=lambda way: way["id"])
            if len(parts) > 1:  # Its first way gives the trail its name
                tags = {**ways[0]["tags"], "name": title}
                others = [*tags.get("alt_name", "").split(";"), *names]
                others = dict.fromkeys(other.strip() for other in others)
                # Also what the others are called, so that their numbers stay known
                tags["alt_name"] = ";".join(n for n in others if n and n != title)
                ways[0] = {**ways[0], "tags": tags}
            done.append(ways)
    return done
