"""
What importing an area would change, for the owner to read first. The real import runs on
temporary copies of the trails, which only its own connection can see.

An import that is rolled back would hold a lock on every trail until it's done, and
nobody could add a section or answer a question about them meanwhile. A copy needs a
moment's read of the real tables, and the database refuses any other change to them.
"""

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Optional

from geoalchemy2.shape import to_shape
from shapely.geometry import LineString
from sqlalchemy import Connection, text
from sqlmodel import Session, SQLModel, func, select

from app.core.db import engine
from app.models.models import (
    Activity,
    CanonicalRoute,
    ClosureSuggestion,
    OfficialTrail,
    SectionSuggestion,
    TrailApproach,
    TrailElevation,
    TrailEnd,
    TrailNotice,
    TrailPoint,
    UserRouteRating,
)
from app.services.elevation import line_key
from app.services.official import shares
from app.services.osm import ImportRun, MapData, import_map_data
from app.services.sections import METERS_PER_MILE
from app.services.trail_line import SAME_PATH_M, TrailLine, facing, geodesic_length
from app.services.trail_lock import lock_for_a_moment

# Everything an import reads or changes, once it has the map data
COPIED: tuple[type[SQLModel], ...] = (
    CanonicalRoute,
    TrailPoint,
    TrailApproach,
    TrailEnd,
    OfficialTrail,
    TrailNotice,
    ClosureSuggestion,
    TrailElevation,
    SectionSuggestion,
)
# How long to wait for a migration to let the tables be read, in milliseconds
LOCK_TIMEOUT_MS = 5000
# Smaller changes of a trail's length aren't worth reading about
MIN_LENGTH_CHANGE = 0.05
# A trail has another line if less than this much of the old one is along the new one
MIN_SAME_LINE = 0.9
# A section that ends this much further along or beside its trail has moved
MIN_SECTION_MOVE_M = 100.0
# How many of each to list, unless all names are asked for
MAX_LISTED = 15
MAX_LONGEST = 5


@dataclass
class Trail:
    id: int
    name: str
    parent_id: Optional[int]
    length_m: float
    line: LineString


@dataclass
class Preview:
    """Trails as they are and as they would be, by id, and what else an import does."""

    before: dict[int, Trail]
    after: dict[int, Trail]
    ratings: dict[int, int]
    hikes: dict[int, int]
    # Kinds of questions, with how many wait now, and how many would
    questions: dict[str, tuple[int, int]]
    run: ImportRun
    missing: list[str] = field(default_factory=list)
    # How many trails would need app.add_elevation again
    without_climb: int = 0


def _copy(connection: Connection) -> tuple[dict[int, int], dict[int, int]]:
    """
    Temporary copies under the same names, which the database looks at first. Returns
    how many ratings and hikes each trail has. Afterwards the connection can't change
    any real table, nor use up a real trail's id.
    """
    connection.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ"))
    connection.execute(text(f"SET LOCAL lock_timeout = {LOCK_TIMEOUT_MS}"))
    lock_for_a_moment(connection)  # Or half of an import could be copied
    for model in COPIED:
        name = model.__tablename__
        connection.execute(
            text(f"CREATE TEMP TABLE {name} (LIKE public.{name} INCLUDING ALL)")
        )
        connection.execute(
            text(f"INSERT INTO pg_temp.{name} SELECT * FROM public.{name}")
        )
        if "id" in model.__table__.columns:
            # The copy would take its ids from the real table's sequence
            ids = f"pg_temp.{name}_id_seq"
            connection.execute(text(f"CREATE TEMP SEQUENCE {name}_id_seq"))
            connection.execute(
                text(
                    f"SELECT setval('{ids}', coalesce(max(id), 0) + 1, false) "
                    f"FROM pg_temp.{name}"
                )
            )
            connection.execute(
                text(
                    f"ALTER TABLE pg_temp.{name} "
                    f"ALTER COLUMN id SET DEFAULT nextval('{ids}')"
                )
            )
        connection.execute(text(f"ANALYZE pg_temp.{name}"))
    ratings, hikes = (
        dict(
            connection.execute(
                select(model.canonical_route_id, func.count())
                .where(model.canonical_route_id.is_not(None))
                .group_by(model.canonical_route_id)
            ).all()
        )
        for model in (UserRouteRating, Activity)
    )
    connection.execute(
        text("SET SESSION CHARACTERISTICS AS TRANSACTION READ ONLY")
    )  # Except for temporary tables
    connection.commit()
    return ratings, hikes


def _trails(session: Session) -> dict[int, Trail]:
    rows = session.exec(
        select(
            CanonicalRoute.id,
            CanonicalRoute.name,
            CanonicalRoute.parent_id,
            CanonicalRoute.length_m,
            CanonicalRoute.geometry,
        ).order_by(CanonicalRoute.id)
    ).all()
    found = {}
    for id, name, parent_id, length_m, geometry in rows:
        line = to_shape(geometry)
        length_m = length_m or TrailLine.of(line).length
        found[id] = Trail(id, name, parent_id, length_m, line)
    return found


def _questions(session: Session) -> dict[str, set]:
    """What an admin is asked, by kind, so that new ones can be told from old ones."""

    def waiting(model, *columns):
        return set(session.exec(select(*columns).where(model.status == "pending")))

    official = waiting(OfficialTrail, OfficialTrail.route_id, OfficialTrail.id)
    return {
        "where people set out": waiting(TrailApproach, TrailApproach.route_id),
        "whether a trail ends at its lake or peak": waiting(
            TrailEnd, TrailEnd.route_id
        ),
        "a trail the official map draws differently": {q for q in official if q[0]},
        "an official trail you don't have": {q for q in official if not q[0]},
    }


def _without_climb(trails: dict[int, Trail], session: Session) -> int:
    keys = session.exec(select(TrailElevation.route_id, TrailElevation.line_key)).all()
    return sum(line_key(TrailLine.of(trails[id].line)) != key for id, key in keys)


def preview_import(data: MapData) -> Preview:
    """Raises TrailsBusy while an import is running. Changes nothing."""
    connection = engine.connect()
    connection.detach()  # Closed at the end, and the copies with it
    try:
        ratings, hikes = _copy(connection)
        run = ImportRun()
        with Session(connection) as session:
            before, asked = _trails(session), _questions(session)
            no_climb = _without_climb(before, session)
            session.commit()
            import_map_data(data, session, run)
            after, asks = _trails(session), _questions(session)
            return Preview(
                before=before,
                after=after,
                ratings=ratings,
                hikes=hikes,
                questions={
                    kind: (len(asked[kind]), len(asks[kind] - asked[kind]))
                    for kind in asks
                },
                run=run,
                missing=data.missing,
                without_climb=_without_climb(after, session) - no_climb,
            )
    finally:
        connection.close()


def _miles(metres: float) -> str:
    return f"{metres / METERS_PER_MILE:.2f}"


def _count(number: int, one: str, many: Optional[str] = None) -> str:
    return f"{number} {one if number == 1 else many or one + 's'}"


def _is_turned(old: Trail, new: Trail) -> bool:
    return facing(new.line, old.line) is not new.line


def _has_another_line(old: Trail, new: Trail) -> bool:
    if old.line.equals(new.line):
        return False
    return shares(old.line, new.line, SAME_PATH_M)[0] < MIN_SAME_LINE


def _has_moved(old: Trail, new: Trail) -> bool:
    """On the ground. Its place in miles also changes when its trail grows or turns."""
    ends = [old.line.coords[i][:2] for i in (0, -1)]
    line = facing(new.line, old.line)
    return any(
        geodesic_length([end, line.coords[i][:2]]) > MIN_SECTION_MOVE_M
        for end, i in zip(ends, (0, -1))
    )


def summary(preview: Preview, all_names: bool = False) -> str:
    """For the owner, in plain words."""
    before, after = preview.before, preview.after
    lines = []

    def used(id: int) -> str:
        ratings = _count(preview.ratings.get(id, 0), "rating")
        return f"{ratings}, {_count(preview.hikes.get(id, 0), 'hike')}"

    def add(title: str, items: list[str], limit: int = MAX_LISTED) -> None:
        shown = items if all_names else items[:limit]
        lines.extend(["", title, *(f"  {item}" for item in shown)])
        if len(shown) < len(items):
            lines.append(f"  and {len(items) - len(shown)} more (--names lists all)")

    def changed(
        what: str, test: Callable[[Trail, Trail], bool], say: Callable, sections=False
    ) -> None:
        """The ones people have rated or hiked most come first."""
        found = [
            (old, after[id])
            for id, old in before.items()
            if id in after and bool(old.parent_id) == sections and test(old, after[id])
        ]
        found.sort(
            key=lambda pair: -(
                preview.ratings.get(pair[0].id, 0) + preview.hikes.get(pair[0].id, 0)
            )
        )
        if found:
            add(
                f"{what}: {len(found)}",
                [f"{say(old, new)} ({used(old.id)})" for old, new in found],
            )

    new = sorted(
        (t for id, t in after.items() if id not in before), key=lambda t: -t.length_m
    )
    lines.append(f"Trails added: {len(new)}")
    if new:
        lines[-1] += ". The longest, in miles one way:" if not all_names else ":"
        limit = len(new) if all_names else MAX_LONGEST
        lines += [f"  {t.name}, {_miles(t.length_m)}" for t in new[:limit]]

    changed(
        "Length changes by more than 5%, in miles one way",
        lambda old, new: abs(new.length_m - old.length_m)
        > MIN_LENGTH_CHANGE * old.length_m,
        lambda old,
        new: f"{new.name}: {_miles(old.length_m)} -> {_miles(new.length_m)}",
    )
    changed(
        "Turned round, to start at the other end", _is_turned, lambda _, new: new.name
    )
    changed(
        "Renamed",
        lambda old, new: old.name != new.name,
        lambda old, new: f"{old.name} -> {new.name}",
    )
    changed(
        "Follow another line on the ground", _has_another_line, lambda _, new: new.name
    )
    changed(
        "Sections that move on the ground",
        _has_moved,
        lambda old,
        new: f"{new.name}: {_miles(old.length_m)} -> {_miles(new.length_m)}",
        sections=True,
    )
    changed(
        "Sections with another name",
        lambda old, new: old.name != new.name,
        lambda old, new: f"{old.name} -> {new.name}",
        sections=True,
    )
    lost = [f"{t.name} ({used(id)})" for id, t in before.items() if id not in after]
    if lost:
        add(f"LOST trails and sections: {len(lost)}", lost)
    if preview.run.unchanged:
        add(
            f"Can't be brought up to date: {len(preview.run.unchanged)}",
            [
                f"{after[id].name}: {why} ({used(id)})"
                for id, why in preview.run.unchanged.items()
            ],
        )

    waited, asked = (sum(found) for found in zip(*preview.questions.values()))
    already = f" ({waited} waited already)" if waited else ""
    add(
        f"New questions for an admin: {asked}{already}",
        [f"{new} about {kind}" for kind, (_, new) in preview.questions.items() if new],
    )

    reasons: dict[str, list[str]] = {}
    for name, why, id in preview.run.left_out:
        if id is None:
            reasons.setdefault(why, []).append(name)
        else:
            reasons.setdefault(f"{why}, but you have it, so it stays", []).append(
                f"{name} ({used(id)})"
            )
    total = sum(map(len, reasons.values()))
    lines += ["", f"Left out: {total}"]
    for why, names in reasons.items():
        listed = f": {', '.join(sorted(names))}" if all_names or "stays" in why else ""
        lines.append(f"  {len(names)} because it {why}{listed}")
    if reasons and not all_names:
        lines.append("  (--names lists them)")

    if preview.without_climb:
        lines += [
            "",
            f"{_count(preview.without_climb, 'trail')} would show no climb until "
            "app.add_elevation has run.",
        ]
    if preview.missing:
        lines += ["", "The map services didn't send everything. Not looked at:"]
        lines += [f"  {what}" for what in preview.missing]
    return "\n".join(lines)
