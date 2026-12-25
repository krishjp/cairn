"""Which trails on the map aren't for hikers: closed ones, and roads for vehicles."""

import re
from collections.abc import Collection
from typing import Any, Dict, Optional

from app.services.osm_lines import MAIN_ROLES, is_closed
from app.services.trail_line import geodesic_length

CLOSED = "is closed to hikers"
ALLOWED = {"yes", "designated", "permissive"}
# A trail is left out if more than this much of it is closed, or is for vehicles
MOST_OF_TRAIL = 0.5
# Shorter closed parts are gates and bridges, or slips of the map
MIN_CLOSED_M = 100.0

VEHICLE_WORDS = r"(?:ohv|atv|utv|orv|jeep|4x4|4wd|motorcycle|snowmobile)s?"
VEHICLES = re.compile(rf"\b{VEHICLE_WORDS}\b")
# "Cherry Lake No OHV-ATV" is for hikers
NO_VEHICLES = re.compile(rf"\bno\W+{VEHICLE_WORDS}(\W+{VEHICLE_WORDS})*\b")
ROADS = re.compile(
    r"\b(road|rd|drive|lane|street|avenue|circle|court|highway|hwy|"
    r"forest (route|rt))\b"
)
# The Forest Service numbers roads by township, as in 5S06. Its trails have an E: 25E207
FOREST_ROAD = re.compile(r"\b(\d{1,2}[NS]\d{1,3}[A-Z]*|N?FR \d+[A-Z]*)\b")
# Names of roads that people hike, and of cattle routes
HIKED = re.compile(r"\b(trail|trl|path|walk|fire (road|rd)|stock drive)\b")
OLD = re.compile(r"\b(old|historic|former)\b")


def is_vehicle_name(name: str, ref: str = "") -> bool:
    """Whether a name or number is one for a road or a vehicle route."""
    words = NO_VEHICLES.sub("", name.casefold())
    if OLD.search(words):
        return False
    if VEHICLES.search(words):
        return True
    if HIKED.search(words):
        return False
    return bool(ROADS.search(words) or FOREST_ROAD.search(f"{name} {ref}"))


def _is_for_vehicles(tags: Dict[str, str]) -> bool:
    """
    Whether a way is a road that nothing says is for hikers: vehicles are allowed, or it
    is named like a road and nothing says they aren't.
    """
    if (
        tags.get("highway") != "track"
        or tags.get("foot") == "designated"
        or tags.get("hiking") == "yes"
        or "sac_scale" in tags
    ):
        return False
    allowed = [tags.get(key) for key in ("motor_vehicle", "vehicle", "motorcar")]
    if ALLOWED & {*allowed, *(tags.get(key) for key in ("ohv", "atv", "motorcycle"))}:
        return True
    if any(allowed) or tags.get("foot") in ALLOWED:
        return False
    return tags.get("4wd_only") == "yes" or is_vehicle_name(
        tags.get("name", ""), tags.get("ref", "")
    )


def _main_ways(element: Dict[str, Any]) -> list[tuple[float, int, Dict[str, str]]]:
    """The length, id and tags of each way of a trail."""
    if element["type"] == "way":
        ways = [{**element, "ref": element["id"]}]
    else:
        ways = [
            member
            for member in element.get("members", [])
            if member["type"] == "way" and member.get("role", "") in MAIN_ROLES
        ]
    return [
        (
            geodesic_length([(p["lon"], p["lat"]) for p in way["geometry"] if p]),
            way.get("ref", 0),
            way.get("tags", {}),
        )
        for way in ways
        if way.get("geometry")
    ]


def closed_part(element: Dict[str, Any]) -> tuple[float, float]:
    """How many metres of a trail are closed to hikers, and which share of it."""
    ways = _main_ways(element)
    closed_m = sum(length for length, _, tags in ways if is_closed(tags))
    total_m = sum(length for length, _, _ in ways)
    return closed_m, closed_m / total_m if total_m else 0.0


def why_left_out(element: Dict[str, Any], on_routes: Collection[int]) -> Optional[str]:
    """
    Why a trail isn't imported, or None if it is. `on_routes` are the ids of the ways
    that hiking routes use.
    """
    if is_closed(element.get("tags", {})) or closed_part(element)[1] > MOST_OF_TRAIL:
        return CLOSED
    if element["type"] == "relation" and element["id"] > 0:
        return None  # Somebody mapped it as a hike
    ways = _main_ways(element)
    road_m = sum(
        length
        for length, id, tags in ways
        if id not in on_routes and _is_for_vehicles(tags)
    )
    if road_m > MOST_OF_TRAIL * sum(length for length, _, _ in ways):
        return "is a road or vehicle route"
    return None


def without_via(name: str) -> str:
    """
    A trail's name without the way to it, which an admin's choice of start adds: "Half
    Dome Trail via John Muir Trail". A via ferrata keeps its name.
    """
    return re.sub(r"(?<=\w) via (?!ferrata\b).+$", "", name, flags=re.IGNORECASE)


def name_via(name: str, way: dict) -> str:
    """The name of a trail that starts where `way`, as TrailApproach keeps it, does."""
    for by in (way.get("via"), way.get("start")):
        if by and by != "Unnamed road" and not have_same_name(by, name):
            return f"{without_via(name)} via {by}"
    return name


def same_name(name: str) -> str:
    """What is left of a name when "Cable Mountain" and "Cable Mountain Trail" match."""
    words = re.sub(r"['’.]", "", without_via(name).casefold())
    words = re.sub(r"\W+", " ", words).strip()
    return re.sub(r"^the | (trail|path|route)$", "", words)


def have_same_name(a: str, b: str) -> bool:
    """Also when only one of them has a space, as in "Flat Top" and "Flattop"."""
    return same_name(a).replace(" ", "") == same_name(b).replace(" ", "")
