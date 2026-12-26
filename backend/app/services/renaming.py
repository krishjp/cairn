"""Trail names that admins choose."""

from typing import Optional

from sqlmodel import Session, select

from app.models.models import CanonicalRoute
from app.services.sections import default_name


def rename(route: CanonicalRoute, name: Optional[str], session: Session) -> None:
    """
    Calls a trail this from now on. Its old name still finds it, and imports keep the
    new one. Sections named after the trail follow. Doesn't commit.
    """
    if not name or name == route.name:
        return
    sections = session.exec(
        select(CanonicalRoute).where(CanonicalRoute.parent_id == route.id)
    ).all()
    ours = [
        s
        for s in sections
        if s.name == default_name(route, s.start_m, s.end_m, session)
    ]
    known_as = route.map_name or route.name
    route.map_name = None if name == known_as else known_as
    route.name = name
    aliases = [*(route.aliases or "").split("\n"), known_as]
    aliases = [a for a in dict.fromkeys(aliases) if a and a != name]
    route.aliases = "\n".join(aliases) or None
    session.flush()
    for section in ours:
        section.name = default_name(route, section.start_m, section.end_m, session)
