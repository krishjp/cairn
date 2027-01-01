"""
Finding places from what someone types: the parks and states that trails are in, and
towns from GeoNames (geonames.org, CC BY 4.0), so that people can look around them.
"""

import gzip
import math
import re
from collections.abc import Sequence
from dataclasses import dataclass
from difflib import get_close_matches
from functools import lru_cache
from pathlib import Path

from sqlalchemy import and_, or_, text
from sqlmodel import Session, func, select

from app.models.models import CanonicalRoute, TrailSearch
from app.services.kept import Kept
from app.services.ranking_service import public_ratings_query
from app.services.trail_search import (
    MIN_FUZZY_LENGTH,
    is_shown,
    key_words,
    plain_words,
    popularity,
)

# Name, state, its short form in the US, latitude and longitude; the largest first
TOWNS = Path(__file__).parents[1] / "data" / "towns.tsv.gz"
# What is shown around a town, in degrees: about 10 miles each way
AROUND_TOWN = 0.15
MAX_PLACES = 5
# How alike a mistyped word must be: 0 to 1
CLOSE = 0.75
# One trail named after a park doesn't make its name mean the park
MIN_TRAILS = 5
# Views of the map this close, as a share of their size, get the same list of trails
VIEW_STEP = 1 / 32
# A new trail or rating may show this much later in the list
kept_views: Kept[tuple[int, list[int]]] = Kept(seconds=300, most=5000)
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


# In the order of the index, one after the other: reading every trail to tell which few
# hundred parks there are takes far longer
NAMES = """
    WITH RECURSIVE named AS (
        (
            SELECT {0} AS name FROM trail_search
            WHERE {0} IS NOT NULL AND parent_id IS NULL ORDER BY 1 LIMIT 1
        )
        UNION ALL
        SELECT (
            SELECT {0} FROM trail_search
            WHERE {0} > named.name AND parent_id IS NULL ORDER BY 1 LIMIT 1
        ) FROM named WHERE named.name IS NOT NULL
    )
    SELECT name FROM named WHERE name IS NOT NULL
"""
PARKS, STATES = text(NAMES.format("area")), text(NAMES.format("region"))


def _names(query, session: Session) -> list[str]:
    return list(session.execute(query).scalars())


def _groups(kind: str, names: list[str], session: Session) -> list[Group]:
    """Those with the most trails first."""
    if not names:
        return []
    column = TrailSearch.area if kind == "park" else TrailSearch.region
    lon, lat = func.ST_X(TrailSearch.start_at), func.ST_Y(TrailSearch.start_at)
    count = func.count()
    rows = session.exec(
        select(
            column, count, func.min(lon), func.min(lat), func.max(lon), func.max(lat)
        )
        .where(column.in_(names), TrailSearch.parent_id.is_(None))
        .group_by(column)
        .order_by(count.desc(), column)
    ).all()
    return [Group(kind, name, n, tuple(bounds)) for name, n, *bounds in rows]


def starts_within(bounds: Sequence[float]):
    """Where clause: the trail starts in this part of the map."""
    return TrailSearch.start_at.op("&&")(func.ST_MakeEnvelope(*bounds, 4326))


def passes(bounds: Sequence[float]):
    """Where clause: some of the trail is there, though it may start far away."""
    area = func.ST_MakeEnvelope(*bounds, 4326)
    line = CanonicalRoute.geometry
    return TrailSearch.route_id.in_(
        select(CanonicalRoute.id).where(
            line.op("&&")(area), func.ST_Intersects(line, area)
        )
    )


def _rounded(bounds: Sequence[float]) -> tuple[float, ...]:
    """To steps that fit the view's size, so that phones on the same spot share one."""
    west, south, east, north = bounds
    size = max(east - west, north - south)
    if size <= 0:
        return tuple(bounds)
    step = 2.0 ** math.floor(math.log2(size * VIEW_STEP))
    return tuple(round(edge / step) * step for edge in bounds)


def popular_within(
    bounds: Sequence[float], limit: int, session: Session
) -> tuple[int, list[int]]:
    """
    How many trails start in a part of the map, and the ids of the popular ones. Its
    edges are rounded a little.
    """
    bounds = _rounded(bounds)
    made = kept_views.get((bounds, limit))
    if made:
        return made
    ratings = public_ratings_query().subquery()
    rows = session.exec(
        select(TrailSearch.route_id, func.count().over())
        .outerjoin(ratings, ratings.c.route_id == TrailSearch.route_id)
        .where(starts_within(bounds), TrailSearch.parent_id.is_(None))
        .order_by(
            popularity(ratings.c.count).desc(), TrailSearch.names, TrailSearch.route_id
        )
        .limit(limit)
    ).all()
    found = (rows[0][1] if rows else 0), [id for id, _ in rows]
    kept_views.keep((bounds, limit), found)
    return found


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


def _states_named(name: str, session: Session) -> list[str]:
    return [s for s in _names(STATES, session) if name == " ".join(plain_words(s))]


def named_groups(query: str, session: Session) -> tuple[list[str], list[str]]:
    """The parks, and the states, that what was typed is the name of."""
    if not key_words(query):
        return [], []
    known = [name for name in _names(PARKS, session) if is_known_as(name, query)]
    parks = _groups("park", known, session)
    return (
        [park.name for park in parks if park.trail_count >= MIN_TRAILS],
        _states_named(place_name(query), session),
    )


def _town_answers(towns: list[Town], session: Session) -> list[dict]:
    if not towns:
        return []
    counts = session.exec(
        select(
            *(
                select(func.count())
                .select_from(TrailSearch)
                .where(starts_within(town.bounds), TrailSearch.parent_id.is_(None))
                .scalar_subquery()
                for town in towns
            )
        )
    ).one()
    counts = [counts] if len(towns) == 1 else counts
    return [
        {
            "kind": "town",
            "name": town.name,
            "detail": town.state,
            "trail_count": count,
            "bounds": town.bounds,
        }
        for town, count in zip(towns, counts)
    ]


def _is_trail_name(words: list[str], session: Session) -> bool:
    """Or the name of something that trails pass."""
    has_words = (
        and_(*(text.contains(f" {word} ") for word in words))
        for text in (TrailSearch.names, TrailSearch.points)
    )
    found = select(TrailSearch.route_id).where(is_shown(), or_(*has_words)).limit(1)
    return session.exec(found).first() is not None


def find_places(query: str, session: Session) -> list[dict]:
    """Places to look around, the likeliest first."""
    words, name = key_words(query), place_name(query)
    if not words:
        return []
    states = _groups("state", _states_named(name, session), session)
    named = towns_named(name)
    parks = _names(PARKS, session)
    # A mistake is only looked for when nothing has the name: "zion" isn't a "Zone"
    # Nor when trails do: "mt baldy" isn't Morro Bay
    alike = [p for p in parks if _has(p, words)]
    if not alike and not named and not _is_trail_name(words, session):
        alike = [p for p in parks if _has(p, words, mistyped=True)]
    parks = _groups("park", alike, session)
    known = [g.answer() for g in parks if is_known_as(g.name, query)]
    others = [g.answer() for g in parks if not is_known_as(g.name, query)]
    # Of many Springdales, the one by Zion. Else the largest: the sort keeps their order
    towns = _town_answers(named, session)
    towns.sort(key=lambda town: -town["trail_count"])
    beginning = [
        town
        for town in _towns()
        if name not in town.names
        and any(typed.startswith(name) for typed in town.names)
    ][:MAX_PLACES]
    beginning = _town_answers(beginning, session)
    # Room for a town among many parks, and the other way round
    best = [*(state.answer() for state in states), *known[:3], *towns[:3]]
    rest = [*others, *beginning, *known[3:], *towns[3:]]
    found = best + rest
    if states or known:  # Towns without trails would only be in the way
        found = [place for place in found if place["trail_count"]]
    return found[:MAX_PLACES]
