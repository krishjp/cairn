"""
Corrects trails from imports before they knew better. See services.corrections.

    python -m app.correct_trails --dry-run
    python -m app.correct_trails --dry-run --report corrections.md
    python -m app.correct_trails --skip 123 456
    python -m app.correct_trails --also 789     entries it isn't certain about

Back up first. It merges entries of one trail, joins its pieces, hides paths too short to
be one, and sets the shapes that the distances shown depend on. Running it again is safe.
"""

import argparse
import sys
from collections import Counter
from itertools import groupby
from pathlib import Path
from typing import Optional

from sqlalchemy import update
from sqlmodel import Session

from app.models.models import CanonicalRoute
from app.services.corrections import (
    Duplicate,
    Entry,
    find_duplicates,
    find_new_shapes,
    find_stubs,
    has_references,
    merge,
    why_not_merged,
)
from app.services.hiding import is_liked
from app.services.pieces import find_pieces, join
from app.services.trail_lock import TrailsBusy, changing_trails

METERS_PER_MILE = 1609.344


def _trail(route: Entry) -> str:
    return f"{route.name} (#{route.id}, {route.length_m / METERS_PER_MILE:.2f} mi)"


def _place(route: Entry) -> str:
    return route.place or "no area"


def correct(
    session: Session,
    dry_run: bool = True,
    skip: Optional[set[int]] = None,
    also: Optional[set[int]] = None,
) -> list[str]:
    """Does it all, and returns what it did, or would do, as Markdown."""
    skip, also = skip or set(), also or set()
    found = [d for d in find_duplicates(session, also) if d.drop.id not in skip]
    sure: list[Duplicate] = []
    for duplicate in found:
        if not duplicate.doubt:
            is_approved = duplicate.drop.id in also
            why = why_not_merged(duplicate, session, is_approved)
            duplicate.doubt = why or ""
        if not duplicate.doubt:
            sure.append(duplicate)
    asked = [d for d in found if d.doubt]
    stubs = [r for r in find_stubs(session, found) if r.id not in skip]
    # Nor one that gets somebody's hikes now
    liked = {
        d.keep.id
        for d in sure
        if is_liked(session.get(CanonicalRoute, d.drop.id), session)
    }
    stays = liked | {d.drop.id for d in asked}
    stubs = [route for route in stubs if route.id not in stays]

    lines = [f"## Merged into the same trail: {len(sure)}", ""]
    for d in sure:
        lines.append(
            f"- {_trail(d.drop)} into {_trail(d.keep)}, {_place(d.keep)}: {d.why}. "
            f"{d.drop_share:.0%} of it is along that trail, and "
            f"{d.keep_share:.0%} the other way round"
        )
    lines += ["", f"## Hidden, too short to be a trail: {len(stubs)}", ""]
    lines += [f"- {_trail(route)}, {_place(route)}" for route in stubs]
    lines += ["", f"## Left for you to decide: {len(asked)}", ""]
    for d in asked:
        lines.append(
            f"- {_trail(d.drop)} or {_trail(d.keep)}, {_place(d.keep)}: {d.doubt}. "
            f"{d.drop_share:.0%} and {d.keep_share:.0%} shared"
        )
    gone = {d.drop.id for d in sure} | {route.id for route in stubs}
    # Nor those that something else happens to, which the next run can look at
    busy = gone | skip | {d.keep.id for d in sure} | {d.drop.id for d in asked}
    pieces = find_pieces(session, busy, also)
    joined = [p for p in pieces if not p.doubt]
    unsure = [p for p in pieces if p.doubt]
    lines += ["", f"## Pieces put into their trail: {len(joined)}", ""]
    for p in joined:
        how = "goes on from it" if p.line else f"{p.away_m:.0f} m from it, only hidden"
        lines.append(
            f"- {_trail(p.drop)} into {_trail(p.keep)}, {_place(p.keep)}: {how}"
        )
    lines += ["", f"## Pieces left for you to decide: {len(unsure)}", ""]
    lines += [
        f"- {_trail(p.drop)} or {_trail(p.keep)}, {_place(p.keep)}: {p.doubt}"
        for p in unsure
    ]
    gone |= {p.drop.id for p in joined} | {p.keep.id for p in joined if p.line}
    shapes = [s for s in find_new_shapes(session) if s[0].id not in gone | skip]
    lines += ["", f"## Another shape: {len(shapes)}", ""]
    counts = Counter((old, new) for _, old, new in shapes)
    lines += [f"- {n}: {old} to {new}" for (old, new), n in counts.most_common()]
    lines += [""]
    lines += [
        f"- {_trail(route)}, {_place(route)}: {old} to {new}"
        for route, old, new in shapes
    ]
    if dry_run:
        return lines

    for d in sure:
        merge(d, session)
        if has_references(d.drop.id, session):
            raise RuntimeError(f"Something still points at trail {d.drop.id}.")
        session.commit()
    # A trail with all of its pieces at once: its hikes only fit the whole line
    for _, pieces_of_one in groupby(joined, key=lambda p: p.keep.id):
        for p in pieces_of_one:
            join(p, session)
            if has_references(p.drop.id, session):
                raise RuntimeError(f"Something still points at trail {p.drop.id}.")
        session.commit()
    session.exec(
        update(CanonicalRoute)
        .where(CanonicalRoute.id.in_([route.id for route in stubs]))
        .values(is_inactive=True)
    )
    for route, old, new in shapes:
        # Unless it changed meanwhile, which sets its shape as well
        session.exec(
            update(CanonicalRoute)
            .where(CanonicalRoute.id == route.id, CanonicalRoute.shape == old)
            .values(shape=new)
        )
    session.commit()
    return lines


def main() -> None:
    parser = argparse.ArgumentParser(description="Correct trails.")
    parser.add_argument("--dry-run", action="store_true", help="Only list them")
    parser.add_argument("--report", type=Path, help="Write the list to this file")
    parser.add_argument("--skip", type=int, nargs="+", help="Ids to leave alone")
    parser.add_argument(
        "--also", type=int, nargs="+", help="Ids to merge that it would ask about"
    )
    args = parser.parse_args()
    try:
        with changing_trails() as connection, Session(connection) as session:
            lines = correct(
                session, args.dry_run, set(args.skip or ()), set(args.also or ())
            )
    except TrailsBusy as e:
        sys.exit(str(e))
    if args.report:
        args.report.write_text("\n".join(lines) + "\n")
    print("\n".join(line for line in lines if args.report is None or line[:2] == "##"))
    print("Nothing was changed." if args.dry_run else "Done.")


if __name__ == "__main__":
    main()
