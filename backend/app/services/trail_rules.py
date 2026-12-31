"""Which trails on the map aren't for hikers: closed ones, and roads for vehicles."""

import re
from collections.abc import Collection, Mapping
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
# "5508", "FS 9952B" or "NFS Route 1756" as the whole name
ROAD_NUMBER = re.compile(
    r"((N?FSR?|USFS)( (route|rte|road|rd))? )?\d+[A-Z]{0,2}(-\d+)?", re.IGNORECASE
)
# The way to a tent, not a hike: "8J1 Campsite Spur Trail", or only "1C5"
CAMPSITE = re.compile(
    r"(.*\b)?campsite( spur| access)?( trail)?|\d[A-Z]\d", re.IGNORECASE
)
# Names of roads that people hike, and of cattle routes
HIKED = re.compile(r"\b(trail|trl|path|walk|fire (road|rd)|stock drive)\b")
# Not "Closed December 1 - June 15", which opens again, nor "Reckless Abandon"
INACTIVE = re.compile(
    r"\bunmaintained\b|\bdecommissioned\b|\bovergrown\b"
    r"|\((permanently )?closed\)|- closed section"
    r"|\((abandoned|abandonnée?)\)|- ?abandoned\b|\bsentier abandonné",
    re.IGNORECASE,
)
BIKE_NAME = re.compile(
    r"\b(mtb|downhill|dh|freeride|bike park|flow trail|jump line|pump ?track"
    r"|skills (area|trail|park)|disc golf)\b",
    re.IGNORECASE,
)
# Up to a lift or a tower. A fire road, or a road to a trail, may be a fine hike
SERVICE_ROAD = re.compile(
    r"\b(access|service|maintenance|utility|lift|chairlift|snowmaking) (road|rd)\b",
    re.IGNORECASE,
)
HIKERS_ROAD = re.compile(r"\b(fire|trail|forest service)\b", re.IGNORECASE)
# From here on the scale of the International Mountain Bicycling Association is black
HARD_BIKE_TRAIL = 3
VIA = re.compile(r"(?<=\w) via (?!ferrata\b)(?=.)", re.IGNORECASE)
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
    # A logging road, even where people may walk
    if ROAD_NUMBER.fullmatch(tags.get("name", "").strip()):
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


def is_inactive_name(name: str) -> bool:
    """
    Whether a name says that the trail is out of use. Of a road it only says that cars
    don't use it, and people go on hiking there.
    """
    name = without_via(name)
    words = name.casefold()
    is_road = ROADS.search(words) or VEHICLES.search(words)
    return bool(INACTIVE.search(name)) and not is_road


def is_inactive_way(tags: Mapping[str, str]) -> bool:
    return (
        "yes" in (tags.get("disused"), tags.get("abandoned"))
        or tags.get("trail_visibility") in ("no", "horrible")
        or is_inactive_name(tags.get("name", ""))
    )


def is_inactive(element: Dict[str, Any]) -> bool:
    """
    Whether a trail is abandoned or closed for good. Faint ones aren't: many are routes
    that people hike. Nor are old roads, which are only out of use for cars.
    """
    tags = element.get("tags", {})
    if is_inactive_name(tags.get("name", "")):
        return True
    ways = _main_ways(element)
    # One put together from ways of the same name only has the tags of its first way
    whole = tags if element["id"] > 0 else {}
    unused_m = sum(
        length
        for length, _, way in ways
        if way.get("highway") != "track"
        and "yes"
        in [on.get(key) for on in (whole, way) for key in ("disused", "abandoned")]
    )
    return unused_m > MOST_OF_TRAIL * sum(length for length, _, _ in ways)


def _is_for_bikes_or_skis(name: str, tags: Mapping[str, str]) -> Optional[str]:
    """What a way of a trail is for, if hardly anybody would walk it."""
    if (
        "sac_scale" in tags
        or tags.get("hiking") in ALLOWED
        or tags.get("route") == "hiking"
        or tags.get("bicycle") == "no"
    ):
        return None
    if tags.get("foot") in ("no", "discouraged"):
        return "not for walkers"
    if tags.get("mtb:type") in ("downhill", "freeride", "dh", "jump"):
        return "a downhill bike line"
    if BIKE_NAME.search(name):
        return "named as a bike or disc golf trail"
    highway = tags.get("highway")
    if (
        SERVICE_ROAD.search(name)
        and not HIKERS_ROAD.search(name)
        and highway in ("track", "service", "unclassified")
    ):
        return "a service road"
    if tags.get("foot") in ALLOWED:
        return None  # Many good trails are for both
    if tags.get("oneway:bicycle") == "yes" or (
        tags.get("oneway") in ("yes", "-1") and highway in ("path", "cycleway")
    ):
        return "one-way for bikes"
    if highway == "cycleway":
        return "a bike path"
    # Rugged hiking trails that bikes may use are hard for them too, like Soldier Pass
    is_for_bikes = tags.get("bicycle") == "designated" or (
        "bicycle" not in tags and not HIKED.search(name.casefold())
    )
    is_hard = tags.get("mtb:scale:imba", "")[:1] in map(str, range(HARD_BIKE_TRAIL, 10))
    if is_for_bikes and is_hard:
        return "a hard bike trail"
    if tags.get("piste:type") == "downhill" and highway == "track":
        return "a ski run"
    return None


def why_not_a_walk(element: Dict[str, Any]) -> Optional[str]:
    """
    Why a trail is hidden though people may walk it: most of it is made for bikes, skis
    or the staff of a resort. None for any other, and for what is mapped as a hike.
    """
    if element["type"] == "relation" and element["id"] > 0:
        return None
    name = without_via(element.get("tags", {}).get("name", ""))
    ways = _main_ways(element)
    found: Dict[str, float] = {}
    for length, _, tags in ways:
        why = _is_for_bikes_or_skis(name, tags)
        if why:
            found[why] = found.get(why, 0) + length
    if sum(found.values()) <= MOST_OF_TRAIL * sum(length for length, _, _ in ways):
        return None
    return max(found, key=found.__getitem__)


def why_left_out(element: Dict[str, Any], on_routes: Collection[int]) -> Optional[str]:
    """
    Why a trail isn't imported, or None if it is. `on_routes` are the ids of the ways
    that hiking routes use.
    """
    if is_closed(element.get("tags", {})) or closed_part(element)[1] > MOST_OF_TRAIL:
        return CLOSED
    if element["type"] == "relation" and element["id"] > 0:
        return None  # Somebody mapped it as a hike
    if CAMPSITE.fullmatch(element.get("tags", {}).get("name", "").strip()):
        return "only leads to a campsite"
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
    via = VIA.search(name)
    return name[: via.start()] if via else name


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
