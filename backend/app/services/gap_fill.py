"""Estimates where a hiker went while their recording was off, from mapped paths."""

import heapq
import logging
from itertools import count

import numpy as np
import requests

from app.services.osm import OVERPASS_URL
from app.services.trail_line import geodesic_length, metres_per_degree

logger = logging.getLogger(__name__)

# How far the end of a recording may be from the path it was on
SNAP_M = 40.0
# A way round this many times the straight line, and this much longer, is a guess
MAX_DETOUR = 3.0
MAX_EXTRA_M = 300.0
# Looked at around the gap, so a path that bends out and back is found
MARGIN_DEGREES = 0.006
FOOTPATHS = ("path", "footway", "steps", "track", "bridleway", "pedestrian", "cycleway")
ROADS = (
    "service",
    "residential",
    "unclassified",
    "living_street",
    "tertiary",
    "secondary",
)
# A road is taken only when it saves this much over a footpath
ROAD_COST = 1.3


class MapUnavailable(RuntimeError):
    pass


def fetch_ways(a, b) -> list[dict]:
    """Everything that can be walked around two (lon, lat) points."""
    west, east = sorted((float(a[0]), float(b[0])))
    south, north = sorted((float(a[1]), float(b[1])))
    box = ",".join(
        f"{v:.4f}"
        for v in (
            south - MARGIN_DEGREES,
            west - MARGIN_DEGREES,
            north + MARGIN_DEGREES,
            east + MARGIN_DEGREES,
        )
    )
    kinds = "|".join(FOOTPATHS + ROADS)
    query = (
        f'[out:json][timeout:25][bbox:{box}];(way["highway"~"^({kinds})$"]'
        '["access"!~"^(no|private)$"]["foot"!~"^(no|private)$"];'
        f'way["highway"~"^({kinds})$"]["access"~"^(no|private)$"]'
        '["foot"~"^(yes|designated)$"];);out geom;'
    )
    try:
        response = requests.post(
            OVERPASS_URL,
            data={"data": query},
            headers={"User-Agent": "Ometto-Project/1.0"},
            timeout=30,
        )
        response.raise_for_status()
        data = response.json()
    except (requests.RequestException, ValueError) as e:
        logger.error(f"Error fetching paths from Overpass: {e}")
        raise MapUnavailable
    if "remark" in data:  # How Overpass reports an incomplete answer
        logger.error(f"Overpass sent an incomplete answer: {data['remark']}")
        raise MapUnavailable
    return data.get("elements", [])


def find_path(a, b, ways: list[dict] | None = None) -> list[list[float]] | None:
    """
    The shortest believable walk between two (lon, lat) points along mapped ways, as
    the points from one to the other, or None if there isn't one.
    """
    ways = fetch_ways(a, b) if ways is None else ways
    scale = metres_per_degree(float(a[1]))
    points: dict = {}
    edges: dict = {}
    segments = []

    def metres(p, q) -> float:
        return float(np.hypot(*((points[p] - points[q]) * scale)))

    def join(p, q, cost: float) -> None:
        length = metres(p, q) * cost
        edges.setdefault(p, []).append((q, length))
        edges.setdefault(q, []).append((p, length))

    for way in ways:
        ids, shape = way.get("nodes", []), way.get("geometry", [])
        if len(ids) != len(shape):
            continue
        cost = 1.0 if way.get("tags", {}).get("highway") in FOOTPATHS else ROAD_COST
        for i, at in zip(ids, shape):
            points[i] = np.array([at["lon"], at["lat"]])
        for p, q in zip(ids, ids[1:]):
            join(p, q, cost)
            segments.append((p, q, cost))
    if not segments:
        return None

    starts = np.array([points[p] for p, _, _ in segments]) * scale
    along = np.array([points[q] for _, q, _ in segments]) * scale - starts

    def snap(name: str, point) -> tuple | None:
        """Adds the nearest spot on any way, joined to the two ends of its segment."""
        target = np.asarray(point, dtype=float) * scale
        squared = np.maximum((along**2).sum(axis=1), 1e-9)
        share = np.clip(((target - starts) * along).sum(axis=1) / squared, 0, 1)
        nearest = starts + along * share[:, None]
        away = np.hypot(*(nearest - target).T)
        best = int(away.argmin())
        if away[best] > SNAP_M:
            return None
        points[name] = nearest[best] / scale
        p, q, cost = segments[best]
        join(name, p, cost)
        join(name, q, cost)
        return best, cost

    first, last = snap("start", a), snap("end", b)
    if first is None or last is None:
        return None
    if first[0] == last[0]:  # Both on one segment
        join("start", "end", first[1])

    order = count()  # Node ids are numbers or names, which can't be compared
    queue = [(0.0, next(order), "start", None)]
    came_from: dict = {}
    while queue:
        so_far, _, node, previous = heapq.heappop(queue)
        if node in came_from:
            continue
        came_from[node] = previous
        if node == "end":
            break
        for neighbour, length in edges.get(node, []):
            if neighbour not in came_from:
                heapq.heappush(queue, (so_far + length, next(order), neighbour, node))
    if "end" not in came_from:
        return None

    path, node = [], "end"
    while node is not None:
        path.append([round(float(v), 6) for v in points[node]])
        node = came_from[node]
    path.reverse()
    straight = geodesic_length([a, b])
    if geodesic_length(path) > max(MAX_DETOUR * straight, straight + MAX_EXTRA_M):
        return None
    return path
