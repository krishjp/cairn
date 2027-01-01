"""Tells whether two names are of one trail, however each map spells them."""

import re
import unicodedata
from typing import Optional

VIA = re.compile(r"(?<=\S) via (?!ferrata\b)(?=.)", re.IGNORECASE)
LOOP = re.compile(r"\bloop\b", re.IGNORECASE)
# "Pond Loop Connector" isn't the loop, and "Peak via Pond Loop" only goes along it
NOT_THE_LOOP = re.compile(
    r" via |\b(access|spur|connector|link|cutoff)\b", re.IGNORECASE
)
# The number of a trail after its name: "Vultee Arch Trail #22", "Quemazon Trail (287)"
NUMBER = re.compile(
    r"\s*(?:\((?:#|no\.? ?)?(\d+[a-z]?)\)|(?:#|\bno\.? ?)(\d+[a-z]?))$", re.IGNORECASE
)
# What maps shorten. Names are only compared like this, never shown.
IN_FULL = {
    "ck": "creek",
    "cr": "creek",
    "crk": "creek",
    "cyn": "canyon",
    "e": "east",
    "fk": "fork",
    "ft": "fort",
    "jct": "junction",
    "lk": "lake",
    "mt": "mount",
    "mtn": "mountain",
    "mtns": "mountains",
    "n": "north",
    "pt": "point",
    "rd": "road",
    "s": "south",
    "spgs": "springs",
    "st": "saint",
    "ste": "sainte",
    "tr": "trail",
    "trl": "trail",
    "w": "west",
}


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
    """
    What is left of a name when "Cable Mountain" and "Cable Mountain Trail" match, and
    "Mt. Storm King" and "Mount Storm King".
    """
    letters = unicodedata.normalize("NFKD", without_via(name))
    words = "".join(c for c in letters if not unicodedata.combining(c)).casefold()
    words = re.sub(r"['’.]", "", words).replace("&", " and ")
    words = re.sub(r"[\W_]+", " ", words).strip()
    words = " ".join(IN_FULL.get(word, word) for word in words.split())
    return re.sub(r"^the | (trail|path|route)$", "", words)


def _number(name: str) -> tuple[str, Optional[str]]:
    """A name without the trail's number, and that. Not if nothing else names it."""
    name = without_via(name).strip()
    found = NUMBER.search(name)
    rest = name[: found.start()] if found else ""
    if not found or same_name(rest) in ("", "trail", "path", "route", "road"):
        return name, None
    return rest, (found[1] or found[2]).casefold()


def trail_number(name: str) -> Optional[str]:
    """The number of a trail in its name, as of "Vultee Arch Trail #22"."""
    return _number(name)[1]


def have_same_name(a: str, b: str) -> bool:
    """
    Also when only one of them has a space, as in "Flat Top" and "Flattop", or a number,
    as in "Vultee Arch Trail #22". Two different numbers are two trails.
    """
    (a, its_number), (b, other_number) = _number(a), _number(b)
    if its_number and other_number and its_number != other_number:
        return False
    return name_key(a) == name_key(b)


def name_key(name: str) -> str:
    """The same for names that may be of one trail. have_same_name has the last word."""
    return same_name(_number(name)[0]).replace(" ", "")


def is_loop_name(name: str) -> bool:
    """Whether a trail is called a loop, and not only a way to one."""
    return bool(LOOP.search(name)) and not NOT_THE_LOOP.search(name)
