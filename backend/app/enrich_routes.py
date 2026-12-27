from typing import Optional

import requests
from sqlmodel import Session, select, update
from app.core.db import engine
from app.models.models import CanonicalRoute
from app.services.photos import find_photos
from app.services.trail_rules import without_via
from app.services.trail_line import TrailLine

SUMMARY_URL = "https://en.wikipedia.org/api/rest_v1/page/summary/"
# An article about somewhere this far from the trail is about another place
MAX_ARTICLE_AWAY_M = 3000.0
ARTICLE_URL = "https://en.wikipedia.org/wiki/"


def fetch_wikipedia_summary(title: str, trail: TrailLine) -> Optional[str]:
    """
    The start of the article with this title, if it's about a place by the trail. Names
    like "Rim Trail" and "Boardwalk" have articles about somewhere or something else.
    """
    print(f"Fetching summary for: {title}...")
    headers = {"User-Agent": "CairnApp/1.0 (contact@cairn.example.com)"}
    try:
        url = SUMMARY_URL + requests.utils.quote(title, safe="")
        response = requests.get(url, headers=headers, timeout=20)
        if response.status_code != 200:
            return None
        article = response.json()
        at = article.get("coordinates")
        if article.get("type") != "standard" or not at:
            return None
        _, away = trail.locate(at["lon"], at["lat"])
        return article.get("extract") if away <= MAX_ARTICLE_AWAY_M else None
    except Exception as e:
        print(f"Error fetching summary: {e}")
        return None


def find_summary(name: str, trail: TrailLine) -> Optional[tuple[str, str]]:
    """The description and the address of the article it is from."""
    titles = [name, f"{name} Trail"]
    if " Trail" in name:  # "Half Dome Trail" -> "Half Dome"
        titles.append(name.replace(" Trail", ""))
    for title in titles:
        if summary := fetch_wikipedia_summary(title, trail):
            address = requests.utils.quote(title.replace(" ", "_"))
            return summary, ARTICLE_URL + address
    return None


def enrich(only_new: bool = False):
    """
    Each trail is saved when it's done, so this can be stopped and run again. With
    `only_new`, trails that were looked at before are left alone, even if nothing was
    found for them.
    """
    with Session(engine) as session:
        # Sections have made-up names, so searching for them finds nothing useful
        ids = session.exec(
            select(CanonicalRoute.id).where(CanonicalRoute.parent_id.is_(None))
        ).all()

        for id in ids:
            route = session.get(CanonicalRoute, id)
            if not route:  # Removed meanwhile
                continue
            if only_new and route.images is not None:
                session.commit()
                continue
            name, trail = without_via(route.name), TrailLine.of(route.geometry)
            description = route.description
            # Descriptions saved before their article was are looked up again
            needs_words = not description or not route.description_source
            # Photos can be missing, or saved before they had credits
            has_photos = any(isinstance(p, dict) for p in route.images or [])
            session.commit()  # Holds nothing in the database during the slow part
            if not needs_words and has_photos:
                continue
            print(f"Processing {name}...")
            found = {}
            if needs_words and (article := find_summary(name, trail)):
                summary, url = article
                if not description:
                    found.update(description=summary, description_source=url)
                    print(f"  Added description for {name}")
                elif summary[:80] == description[:80]:  # Edited a little, perhaps
                    found["description_source"] = url
                    print(f"  Found the article for {name}")
            if not has_photos:
                found["images"] = find_photos(name, trail)
                print(f"  Found {len(found['images'])} photos for {name}")
            if found:
                session.exec(
                    update(CanonicalRoute).where(CanonicalRoute.id == id).values(found)
                )
                session.commit()

    print("Enrichment complete.")


if __name__ == "__main__":
    enrich()
