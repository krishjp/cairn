"""Guards the scripts that delete data."""

import argparse
import sys
from typing import Optional

from sqlalchemy.engine import make_url

from app.core.config import settings


def confirm_destruction(what: str, yes_really: Optional[str] = None) -> None:
    """Stop unless this is development and the person names the database."""
    if not settings.is_development:
        raise SystemExit(f"Refusing to {what}: this only runs in development.")
    name = make_url(settings.DATABASE_URL).database
    if yes_really is None:
        if not sys.stdin.isatty():
            raise SystemExit(f"Refusing to {what}. Pass --yes-really {name}")
        print(f"This will {what} in the database {name!r}.")
        yes_really = input("Type the database name to go on: ")
    if yes_really != name:
        raise SystemExit("That isn't the database name, so nothing was changed.")


def confirm_from_command_line(what: str, argv: Optional[list] = None) -> None:
    parser = argparse.ArgumentParser(description=f"{what.capitalize()}.")
    parser.add_argument("--yes-really", metavar="DATABASE_NAME")
    confirm_destruction(what, parser.parse_args(argv).yes_really)
