from typing import Optional

import requests
from sqlmodel import Session, select
from app.core.db import engine
from app.models.models import CanonicalRoute
from app.services.photos import find_photos
from app.services.trail_line import TrailLine

SUMMARY_URL = "https://en.wikipedia.org/api/rest_v1/page/summary/"
# An article about somewhere this far from the trail is about another place
MAX_ARTICLE_AWAY_M = 3000.0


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


def enrich():
    with Session(engine) as session:
        # Sections have made-up names, so searching for them finds nothing useful
        stmt = select(CanonicalRoute).where(CanonicalRoute.parent_id.is_(None))
        routes = session.exec(stmt).all()

        for route in routes:
            print(f"Processing {route.name}...")
            trail = TrailLine.of(route.geometry)

            # 1. Fetch description if missing
            if not route.description:
                summary = fetch_wikipedia_summary(route.name, trail)
                if not summary:
                    # Try with "Trail" appended if not found
                    summary = fetch_wikipedia_summary(f"{route.name} Trail", trail)

                if not summary and " Trail" in route.name:
                    # Try stripping " Trail" (e.g. "Half Dome Trail" -> "Half Dome")
                    summary = fetch_wikipedia_summary(
                        route.name.replace(" Trail", ""), trail
                    )

                if summary:
                    route.description = summary
                    print(f"  Added description for {route.name}")

            # 2. Fetch photos if missing, or saved before they had credits
            if not any(isinstance(p, dict) for p in route.images or []):
                route.images = find_photos(route.name, trail)
                print(f"  Found {len(route.images)} photos for {route.name}")

            session.add(route)
            session.commit()  # Commit each to avoid losing progress

    print("Enrichment complete.")


if __name__ == "__main__":
    enrich()
