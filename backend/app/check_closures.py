"""
Asks national parks which trails are closed, and saves suggestions for an admin to
answer under trail notices. Never changes a notice itself. Run it once a day or so.
"""

import sys

from sqlmodel import Session

from app.core.db import engine
from app.services.closures import check_source
from app.services.park_closures import SOURCES, SourceError


def check_closures(session: Session) -> bool:
    """Whether every park answered. One that didn't has its suggestions left alone."""
    is_complete = True
    for source in SOURCES:
        try:
            said = check_source(source, session)
        except SourceError as e:
            is_complete = False
            said = [f"Couldn't check, {e}. Nothing was changed."]
        for line in said or ["Nothing new."]:
            print(f"{source.name}: {line}")
    return is_complete


if __name__ == "__main__":
    with Session(engine) as session:
        sys.exit(0 if check_closures(session) else 1)
