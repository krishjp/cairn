"""Adds the notices in sample_data/trail_notices.json to the trails they are about."""

import json
from pathlib import Path

from sqlmodel import Session, select

from app.core.db import engine
from app.models.models import CanonicalRoute, TrailNotice
from app.services.notices import NoticeFields

STARTER_FILE = Path(__file__).parent / "sample_data" / "trail_notices.json"


def load_notices(entries: list[dict], session: Session) -> int:
    """
    How many were added. A trail that ever had a notice of the same kind is left alone,
    so running this again adds nothing, and keeps what an admin changed or ended.
    """
    added = 0
    for entry in entries:
        name, osm_id = entry["trail"], entry["osm_id"]
        # Minus the id when we put the trail together from paths. The name is checked
        # too, since a hiking route and a path can have the same number.
        matches = session.exec(
            select(CanonicalRoute).where(CanonicalRoute.osm_id.in_([osm_id, -osm_id]))
        ).all()
        trails = [
            t
            for t in matches
            if name.casefold() in f"{t.name}\n{t.aliases or ''}".casefold()
        ]
        if not trails:
            print(f"{name}: not one of our trails")
        for trail in trails:
            fields = NoticeFields.model_validate(entry["notice"])
            known = session.exec(
                select(TrailNotice.id).where(
                    TrailNotice.route_id == trail.id, TrailNotice.kind == fields.kind
                )
            ).first()
            if known:
                print(f"{trail.name}: already has a {fields.kind} notice")
                continue
            session.add(TrailNotice(route_id=trail.id, **fields.values()))
            print(f"{trail.name}: added a {fields.kind} notice")
            added += 1
    session.commit()
    return added


if __name__ == "__main__":
    with Session(engine) as session:
        count = load_notices(json.loads(STARTER_FILE.read_text()), session)
    print(f"Done! Added {count} notices.")
