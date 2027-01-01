"""
Saves how often people read about each trail on Wikipedia in a month. Searches use it
to list the popular trails of a place first. An article counts if it has the trail's
name, or what the trail leads to, and is about somewhere beside it.

For every trail this takes about an hour, which is as fast as Wikipedia allows. Run it
again for newer numbers.
"""

import argparse
import sys
import time
from collections import defaultdict
from collections.abc import Iterator
from urllib.parse import unquote

import requests
from sqlmodel import Session, func, select, update

from app.core.db import engine
from app.models.models import CanonicalRoute
from app.services.trail_names import without_via

URL = "https://en.wikipedia.org/w/api.php"
HEADERS = {"User-Agent": "Ometto-Project/1.0"}
AT_ONCE = 50  # The most titles that it takes
DAYS = 60  # The most that it counts
DAYS_A_MONTH = 30
# Without an account it answers about ten requests a minute
PAUSE_S = 6
MAX_TRIES = 4
MAX_WAIT_S = 120
# An article about somewhere farther from the trail is about another place
BESIDE_M = 3000
# Read by more people than ever go hiking there
NOT_PLACES_TO_HIKE = ("city", "adm", "country", "state", "railwaystation", "airport")


def _batches(titles: list[str]) -> list[tuple[str, ...]]:
    return [tuple(titles[i : i + AT_ONCE]) for i in range(0, len(titles), AT_ONCE)]


def _ask(params: dict) -> dict:
    for left in reversed(range(MAX_TRIES)):
        time.sleep(PAUSE_S)
        response = requests.get(URL, params=params, headers=HEADERS, timeout=30)
        if response.status_code not in (429, 503) or not left:
            break
        wait = response.headers.get("Retry-After", "")
        time.sleep(min(int(wait) if wait.isdigit() else 30, MAX_WAIT_S))
    response.raise_for_status()
    answer = response.json()
    if "error" in answer:  # Sent as if all were well, and would count as no readers
        raise requests.RequestException(answer["error"].get("info", "an error"))
    return answer


def _pages(titles: tuple[str, ...], **what: str | int) -> Iterator[tuple[str, dict]]:
    """
    Each title with its article, or the one it was moved to. An article's facts can come
    in several parts.
    """
    params = {
        "action": "query",
        "titles": "|".join(titles),
        "redirects": 1,
        "format": "json",
        "formatversion": 2,
        **what,
    }
    goes_to: dict[str, str] = {}
    more: dict = {}
    while True:
        answer = _ask({**params, **more})
        part = answer.get("query", {})
        for change in part.get("normalized", []) + part.get("redirects", []):
            goes_to[change["from"]] = change["to"]
        pages = {page["title"]: page for page in part.get("pages", [])}
        for title in titles:
            page = title
            for _ in range(3):  # Tidied up, then moved, perhaps twice
                page = goes_to.get(page, page)
            if page in pages and not pages[page].get("missing"):
                yield title, pages[page]
        more = answer.get("continue", {})
        if not more:
            return


def titles_for(name: str, source: str | None) -> set[str]:
    """What an article about a trail, or where it leads, may be called."""
    name = without_via(name)
    titles = {name, name.removesuffix(" Trail"), name.removesuffix(" Loop")}
    if source:
        titles.add(unquote(source.rsplit("/", 1)[-1]).replace("_", " "))
    # These mean something in an address or a title
    return {title for title in titles if title and not set(title) & set("#<>[]|{}")}


def places_of(titles: tuple[str, ...]) -> dict[str, tuple[float, float]]:
    """Where the articles that are about a place are, as (longitude, latitude)."""
    return {
        title: (at["lon"], at["lat"])
        for title, page in _pages(
            titles, prop="coordinates", coprop="type", colimit="max"
        )
        for at in page.get("coordinates", [])[:1]
        if not (at.get("type") or "").startswith(NOT_PLACES_TO_HIKE)
    }


def views_of(titles: tuple[str, ...]) -> dict[str, int]:
    """How often each article is read in a month."""
    views: dict[str, int] = defaultdict(int)
    for title, page in _pages(titles, prop="pageviews", pvipdays=DAYS):
        days = page.get("pageviews") or {}
        views[title] += sum(count or 0 for count in days.values())
    return {title: round(sum_ * DAYS_A_MONTH / DAYS) for title, sum_ in views.items()}


def _beside(ids: list[int], at: tuple[float, float], session: Session) -> list[int]:
    """The trails that go past a place."""
    place = func.ST_SetSRID(func.ST_MakePoint(*at), 4326)
    return session.exec(
        select(CanonicalRoute.id).where(
            CanonicalRoute.id.in_(ids),
            func.ST_DistanceSphere(CanonicalRoute.geometry, place) <= BESIDE_M,
        )
    ).all()


def add_article_views(session: Session, only_new: bool = False) -> bool:
    """Whether there was an answer for every trail."""
    todo = select(
        CanonicalRoute.id, CanonicalRoute.name, CanonicalRoute.description_source
    ).where(CanonicalRoute.parent_id.is_(None))
    if only_new:
        todo = todo.where(CanonicalRoute.article_views.is_(None))
    trails: dict[str, list[int]] = defaultdict(list)
    everyone = set()
    for id, name, source in session.exec(todo).all():
        everyone.add(id)
        for title in titles_for(name, source):
            trails[title].append(id)
    session.commit()  # Holds nothing in the database while waiting
    batches = _batches(sorted(trails))
    print(f"{len(everyone)} trails, {len(trails)} titles to look for", flush=True)
    best: dict[int, int] = dict.fromkeys(everyone, 0)
    try:
        beside: dict[str, list[int]] = {}
        for number, titles in enumerate(batches, 1):
            for title, at in places_of(titles).items():
                if ids := _beside(trails[title], at, session):
                    beside[title] = ids
            session.commit()
            if number % 20 == 0:
                print(f"[{number}/{len(batches)}] {len(beside)} articles", flush=True)
        for titles in _batches(sorted(beside)):
            for title, views in views_of(titles).items():
                for id in beside[title]:
                    best[id] = max(best[id], views)
    except requests.RequestException as e:
        print(f"Stopping: Wikipedia isn't answering ({type(e).__name__})")
        return False
    by_views = defaultdict(list)
    for id, views in best.items():
        by_views[views].append(id)
    for views, ids in by_views.items():
        session.exec(
            update(CanonicalRoute)
            .where(CanonicalRoute.id.in_(ids))
            .values(article_views=views)
        )
    session.commit()
    print(f"Done: {len(everyone) - len(by_views[0])} trails have an article")
    return True


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--only-new", action="store_true", help="Not looked up before")
    only_new = parser.parse_args().only_new
    with Session(engine) as session:
        sys.exit(0 if add_article_views(session, only_new) else 1)
