import requests
from sqlmodel import Session, select
from app.core.db import engine
from app.models.models import CanonicalRoute
from app.services.photos import find_photos
from app.services.trail_line import TrailLine


def fetch_wikipedia_summary(title: str):
    print(f"Fetching summary for: {title}...")
    url = "https://en.wikipedia.org/api/rest_v1/page/summary/" + requests.utils.quote(
        title
    )
    headers = {"User-Agent": "CairnApp/1.0 (contact@cairn.example.com)"}
    try:
        response = requests.get(url, headers=headers)
        if response.status_code == 200:
            data = response.json()
            return data.get("extract")
        return None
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

            # 1. Fetch description if missing
            if not route.description:
                summary = fetch_wikipedia_summary(route.name)
                if not summary:
                    # Try with "Trail" appended if not found
                    summary = fetch_wikipedia_summary(f"{route.name} Trail")

                if not summary and " Trail" in route.name:
                    # Try stripping " Trail" (e.g. "Half Dome Trail" -> "Half Dome")
                    summary = fetch_wikipedia_summary(route.name.replace(" Trail", ""))

                if summary:
                    route.description = summary
                    print(f"  Added description for {route.name}")

            # 2. Fetch photos if missing, or saved before they had credits
            if not any(isinstance(p, dict) for p in route.images or []):
                route.images = find_photos(route.name, TrailLine.of(route.geometry))
                print(f"  Found {len(route.images)} photos for {route.name}")

            session.add(route)
            session.commit()  # Commit each to avoid losing progress

    print("Enrichment complete.")


if __name__ == "__main__":
    enrich()
