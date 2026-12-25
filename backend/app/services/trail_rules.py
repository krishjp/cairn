"""Which trails on the map aren't for hikers."""

from typing import Any, Dict, Optional

from app.services.osm_lines import MAIN_ROLES, is_closed
from app.services.trail_line import geodesic_length

# A trail is left out if more than this much of it is closed
MOST_OF_TRAIL = 0.5
# Shorter closed parts are gates and bridges, or slips of the map
MIN_CLOSED_M = 100.0


def _main_ways(element: Dict[str, Any]) -> list[tuple[float, Dict[str, str]]]:
    """The length and tags of each way of a trail."""
    if element["type"] == "way":
        ways = [element]
    else:
        ways = [
            member
            for member in element.get("members", [])
            if member["type"] == "way" and member.get("role", "") in MAIN_ROLES
        ]
    return [
        (
            geodesic_length([(p["lon"], p["lat"]) for p in way["geometry"] if p]),
            way.get("tags", {}),
        )
        for way in ways
        if way.get("geometry")
    ]


def closed_part(element: Dict[str, Any]) -> tuple[float, float]:
    """How many metres of a trail are closed to the public, and which share of it."""
    ways = _main_ways(element)
    closed_m = sum(length for length, tags in ways if is_closed(tags))
    total_m = sum(length for length, _ in ways)
    return closed_m, closed_m / total_m if total_m else 0.0


def why_left_out(element: Dict[str, Any]) -> Optional[str]:
    """Why a trail isn't imported, or None if it is."""
    if is_closed(element.get("tags", {})) or closed_part(element)[1] > MOST_OF_TRAIL:
        return "is closed to hikers"
    return None
