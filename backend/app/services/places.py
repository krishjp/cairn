"""
Finding places from what someone types: the parks and states that trails are in, and
towns from GeoNames (geonames.org, CC BY 4.0), so that people can look around them.
"""

import gzip
import logging
import re
import time
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from difflib import get_close_matches
from functools import lru_cache
from pathlib import Path
from threading import Lock, Thread

import numpy as np
from sqlmodel import Session, func, select

from app.models.models import CanonicalRoute
from app.services.ranking_service import public_ratings_query
from app.services.trail_search import (
    MIN_FUZZY_LENGTH,
    key_words,
    plain_words,
    popularity,
)

logger = logging.getLogger(__name__)

# Name, state, its short form in the US, latitude and longitude; the largest first
TOWNS = Path(__file__).parents[1] / "data" / "towns.tsv.gz"
# What is shown around a town, in degrees: about 10 miles each way
AROUND_TOWN = 0.15
MAX_PLACES = 5
# How alike a mistyped word must be: 0 to 1
CLOSE = 0.75
KEPT_S = 600
# One trail named after a park doesn't make its name mean the park
MIN_TRAILS = 5
# "Zion National Park" goes by Zion
KIND = re.compile(
    r"\s+(national|state|provincial|regional|county|city|metropolitan|wilderness"
    r"|park|preserve|forest|recreation|conservation|open space|monument)\b.*$",
    re.IGNORECASE,
)
# Unlike "mount", which tells Mount Washington from the state
FILLER = {"trail", "trails", "hike", "hikes", "hiking", "popular", "best", "top"}
FILLER |= {"near", "around", "in", "at", "to", "the"}


@dataclass(frozen=True)
class Town:
    name: str
    state: str
    lat: float
    lon: float
    names: tuple[str, ...]  # What it can be typed as

    @property
    def bounds(self) -> list[float]:
        return [
            self.lon - AROUND_TOWN,
            self.lat - AROUND_TOWN,
            self.lon + AROUND_TOWN,
            self.lat + AROUND_TOWN,
        ]


@lru_cache(maxsize=1)
def _towns() -> list[Town]:
    towns = []
    with gzip.open(TOWNS, "rt", encoding="utf-8") as file:
        for line in file:
            name, state, short, lat, lon = line.rstrip("\n").split("\t")
            typed = " ".join(plain_words(name))
            names = (typed, f"{typed} {' '.join(plain_words(state))}")
            if short:
                names += (f"{typed} {short.lower()}",)
            towns.append(Town(name, state, float(lat), float(lon), names))
    return towns


def place_name(query: str) -> str:
    """The place in "popular hikes in Zion"."""
    words = plain_words(query)
    return " ".join([w for w in words if w not in FILLER] or words)


def towns_named(name: str) -> list[Town]:
    return [town for town in _towns() if name in town.names]


def is_known_as(area: str, query: str) -> bool:
    """Whether what was typed is a park's whole name, or all but what kind it is."""
    words = key_words(query)
    return words in (key_words(area), key_words(KIND.sub("", area)))


@dataclass(frozen=True)
class Group:
    """The trails of one park or state."""

    kind: str
    name: str
    trail_count: int
    bounds: tuple[float, float, float, float]  # Of where they start

    def answer(self) -> dict:
        return {
            "kind": self.kind,
            "name": self.name,
            "detail": None,
            "trail_count": self.trail_count,
            "bounds": self.bounds,
        }


@dataclass(frozen=True)
class Trails:
    """Every trail that is shown, the most popular first, and the places they are in."""

    ids: np.ndarray
    starts: np.ndarray  # Longitude and latitude
    groups: list[Group]  # Those with the most trails first

    def within(self, bounds: Sequence[float]) -> np.ndarray:
        """Which of the trails start there."""
        west, south, east, north = bounds
        lon, lat = self.starts[:, 0], self.starts[:, 1]
        return (lon >= west) & (lon <= east) & (lat >= south) & (lat <= north)


# Reading every trail's start takes a moment, and only imports change them
_known: tuple[float, Trails] | None = None
_reading = Lock()


def forget_trails() -> None:
    global _known
    _known = None


def all_trails(session: Session) -> Trails:
    """As they were about KEPT_S ago, or longer after a quiet time: reading them again
    can take many seconds, so it is done aside and nobody waits for it."""
    known = _known
    if not known:
        with _reading:  # Together, so that they are read once
            return _known[1] if _known else _read_now(session)
    if time.monotonic() - known[0] >= KEPT_S and _reading.acquire(blocking=False):
        try:
            Thread(target=_read_aside, args=(session.get_bind().engine,)).start()
        except BaseException:
            _reading.release()
            raise
    return known[1]


def _read_now(session: Session) -> Trails:
    global _known
    trails = _read(session)
    _known = (time.monotonic(), trails)
    return trails


def _read_aside(engine) -> None:
    """Holding `_reading`, which this lets go of."""
    try:
        with Session(engine) as session:
            _read_now(session)
    except Exception:  # The old ones still do, and the next search tries again
        logger.exception("Couldn't read the trails again")
    finally:
        _reading.release()


def read_ahead(engine) -> None:
    """Reads the trails as the server starts, so that the first search needn't."""
    _reading.acquire()
    Thread(target=_read_aside, args=(engine,), daemon=True).start()


def _read(session: Session) -> Trails:
    start = func.ST_StartPoint(CanonicalRoute.geometry)
    ratings = public_ratings_query().subquery()
    rows = session.exec(
        select(
            CanonicalRoute.id,
            func.ST_X(start),
            func.ST_Y(start),
            CanonicalRoute.area,
            CanonicalRoute.region,
        )
        .outerjoin(ratings, ratings.c.route_id == CanonicalRoute.id)
        .where(
            CanonicalRoute.parent_id.is_(None), CanonicalRoute.is_inactive.is_not(True)
        )
        .order_by(
            popularity(ratings.c.count).desc(), CanonicalRoute.name, CanonicalRoute.id
        )
    ).all()
    starts = np.array([row[1:3] for row in rows], dtype=float).reshape(-1, 2)
    members: dict[tuple[str, str], list[int]] = defaultdict(list)
    for number, (*_, area, region) in enumerate(rows):
        for kind, name in (("park", area), ("state", region)):
            if name:
                members[kind, name].append(number)
    groups = [
        Group(
            kind,
            name,
            len(numbers),
            (
                *starts[numbers].min(axis=0).tolist(),
                *starts[numbers].max(axis=0).tolist(),
            ),
        )
        for (kind, name), numbers in members.items()
    ]
    groups.sort(key=lambda group: (-group.trail_count, group.name))
    return Trails(np.array([row[0] for row in rows], dtype=int), starts, groups)


def popular_within(
    bounds: Sequence[float], limit: int, session: Session
) -> tuple[int, list[int]]:
    """How many trails start in a part of the map, and the ids of the popular ones."""
    trails = all_trails(session)
    found = trails.ids[trails.within(bounds)]
    return len(found), found[:limit].tolist()


def _has(name: str, words: list[str], mistyped: bool = False) -> bool:
    """Every word begins one of the name's, or is close to one if `mistyped`."""
    parts = plain_words(name)
    return all(
        any(part.startswith(word) for part in parts)
        or (
            mistyped
            and len(word) >= MIN_FUZZY_LENGTH
            and get_close_matches(word, parts, n=1, cutoff=CLOSE)
        )
        for word in words
    )


def _is_state(group: Group, name: str) -> bool:
    return group.kind == "state" and name == " ".join(plain_words(group.name))


def named_groups(query: str, session: Session) -> tuple[list[str], list[str]]:
    """The parks, and the states, that what was typed is the name of."""
    if not key_words(query):
        return [], []
    name = place_name(query)
    groups = all_trails(session).groups
    return (
        [
            group.name
            for group in groups
            if group.kind == "park"
            and group.trail_count >= MIN_TRAILS
            and is_known_as(group.name, query)
        ],
        [group.name for group in groups if _is_state(group, name)],
    )


def _town_answer(town: Town, trails: Trails) -> dict:
    return {
        "kind": "town",
        "name": town.name,
        "detail": town.state,
        "trail_count": int(trails.within(town.bounds).sum()),
        "bounds": town.bounds,
    }


def find_places(query: str, session: Session) -> list[dict]:
    """Places to look around, the likeliest first."""
    words, name = key_words(query), place_name(query)
    if not words:
        return []
    trails = all_trails(session)
    groups = trails.groups
    states = [group.answer() for group in groups if _is_state(group, name)]
    parks = [g for g in groups if g.kind == "park"]
    named = towns_named(name)
    # A mistake is only looked for when nothing has the name: "zion" isn't a "Zone"
    parks = [g for g in parks if _has(g.name, words)] or [
        g for g in parks if not named and _has(g.name, words, mistyped=True)
    ]
    known = [g.answer() for g in parks if is_known_as(g.name, query)]
    others = [g.answer() for g in parks if not is_known_as(g.name, query)]
    # Of many Springdales, the one by Zion. Else the largest: the sort keeps their order
    towns = [_town_answer(town, trails) for town in named]
    towns.sort(key=lambda town: -town["trail_count"])
    beginning = [
        town
        for town in _towns()
        if name not in town.names
        and any(typed.startswith(name) for typed in town.names)
    ][:MAX_PLACES]
    beginning = [_town_answer(town, trails) for town in beginning]
    # Room for a town among many parks, and the other way round
    best = [*states, *known[:3], *towns[:3]]
    rest = [*others, *beginning, *known[3:], *towns[3:]]
    found = best + rest
    if states or known:  # Towns without trails would only be in the way
        found = [place for place in found if place["trail_count"]]
    return found[:MAX_PLACES]
