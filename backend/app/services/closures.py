"""
Matches the closures that parks publish to our trails, and asks an admin about them.
Nothing here changes what hikers see until an admin answers.
"""

import re
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Iterable, Optional

import numpy as np
import shapely
from geoalchemy2.shape import from_shape, to_shape
from shapely.geometry import LineString
from sqlmodel import Session, func, or_, select

from app.models.models import CanonicalRoute, ClosureSuggestion, TrailNotice, TrailPoint
from app.services import park_closures
from app.services.notices import (
    MAX_TEXT_LENGTH,
    NoticeFields,
    NoticeText,
    is_over,
    locked_notice,
    new_notice,
    notice_fields,
    set_fields,
)
from app.services.official import same_name
from app.services.park_closures import Closure, Source, read_source
from app.services.sections import METERS_PER_MILE, end_tolerance
from app.services.trail_line import SAME_PATH_M, TrailLine

# Closed lines are followed along a trail in steps of this
STEP_M = 20.0
# Closed parts with less than this between them are one
JOIN_M = 100.0
# Of a trail with the same name, at least this much is closed. Under another name it is
# more, since trails often share a few metres where they meet.
MIN_CLOSED_M = 50.0
MIN_OTHER_NAME_M = 400.0
# A trail is closed as a whole if no more than either of these is left open
MAX_OPEN_M = 200.0
MAX_OPEN_SHARE = 0.05
# Ends this close to a trail's are its start or end
AT_END_M = 80.0
# A closed part that moved less than this hasn't changed
SAME_PART_M = 160.0
MAX_PARTS_NAMED = 3
# Signs say something about a place, but aren't one
PLACE_KINDS = {"trailhead", "pass", "peak", "waterfall", "viewpoint", "junction"}
# Words that can mean only a part of a trail is closed
PART = re.compile(
    r"\b(part|parts|partially|portions?|sections?|segments?|between|from|beyond|past"
    r"|near|above|below|until|to|miles?|mi|only|open|reopened|except|halfway)\b",
    re.IGNORECASE,
)
# "to all users" and "due to" are about something else
NOT_PART = re.compile(r"\b(due to|closed to (all|hikers|the public))\b", re.IGNORECASE)
REASON = re.compile(r"\bdue to [^.;()]{3,100}(?=[.;]|$)", re.IGNORECASE)


class SuggestionError(ValueError):
    """The message is shown to the admin."""

    def __init__(self, message: str, status: int):
        super().__init__(message)
        self.status = status


@dataclass
class Trail:
    id: int
    name: str
    aliases: Optional[str]
    shape: LineString


@dataclass
class Match:
    """What one source says is closed on one of our trails."""

    trail: Trail
    length_m: float
    parts: list[list[float]]
    closures: list[Closure] = field(default_factory=list)

    @property
    def names(self) -> str:
        return ", ".join(sorted({c.name for c in self.closures if c.name}))

    @property
    def words(self) -> str:
        return " ".join(sorted({c.words for c in self.closures if c.words}))

    @property
    def start_on(self) -> Optional[date]:
        days = [c.start_on for c in self.closures]
        return None if None in days else min(days)

    @property
    def end_on(self) -> Optional[date]:
        days = [c.end_on for c in self.closures]
        return None if None in days else max(days)


# Matching


def _join(parts: Iterable[Iterable[float]]) -> list[list[float]]:
    joined: list[list[float]] = []
    for start, end in sorted(parts):
        if joined and start - joined[-1][1] <= JOIN_M:
            joined[-1][1] = max(joined[-1][1], end)
        else:
            joined.append([start, end])
    return joined


def closed_parts(trail: TrailLine, paths: list[list]) -> list[list[float]]:
    """The parts of a trail that run along closed lines, in metres from its start."""
    parts = []
    for path in paths:
        closed = TrailLine(path)
        if not closed.length:
            continue
        steps = np.linspace(0, closed.length, int(closed.length // STEP_M) + 2)
        places = [trail.locate_all(*closed.point_at(at), SAME_PATH_M) for at in steps]
        # A trail can pass a place twice. Two passes belong together if going from one
        # to the other along the trail is about as far as along the closed line.
        furthest = 3 * (steps[1] - steps[0]) + 10
        parts += [
            (min(a, b), max(a, b))
            for here, there in zip(places, places[1:])
            for a in here
            for b in there
            if abs(a - b) <= furthest
        ]
    return [[round(m, 1) for m in part] for part in _join(parts)]


def _total(parts: list[list[float]]) -> float:
    return sum(end - start for start, end in parts)


def _trails_near(closures: list[Closure], session: Session) -> list[Trail]:
    """Whole trails around the closures. A notice on a trail also shows on its sections."""
    if not closures:
        return []
    points = np.concatenate([np.array(p)[:, :2] for c in closures for p in c.paths])
    area = shapely.box(*points.min(axis=0), *points.max(axis=0)).buffer(0.001)
    rows = session.exec(
        select(
            CanonicalRoute.id,
            CanonicalRoute.name,
            CanonicalRoute.aliases,
            CanonicalRoute.geometry,
        )
        .where(
            CanonicalRoute.parent_id.is_(None),
            CanonicalRoute.geometry.intersects(from_shape(area, 4326)),
        )
        .order_by(CanonicalRoute.id)
    ).all()
    return [Trail(id, name, more, to_shape(line)) for id, name, more, line in rows]


def match_closures(
    closures: list[Closure], trails: list[Trail]
) -> tuple[list[Match], list[str]]:
    """The trails that are closed or partly closed, and the closures on none of them."""
    matches, unmatched = [], {c.name or "a trail without a name" for c in closures}
    for trail in trails:
        line = TrailLine.of(trail.shape)
        ours = {same_name(n) for n in [trail.name, *(trail.aliases or "").split("\n")]}
        match = Match(trail, line.length, [])
        for closure in closures:
            around = shapely.MultiLineString(
                [np.array(p)[:, :2] for p in closure.paths]
            )
            if not shapely.box(*around.bounds).buffer(0.001).intersects(trail.shape):
                continue
            parts = closed_parts(line, closure.paths)
            is_same = bool(closure.name) and same_name(closure.name) in ours
            if _total(parts) >= (MIN_CLOSED_M if is_same else MIN_OTHER_NAME_M):
                match.closures.append(closure)
                match.parts = _join([*match.parts, *parts])
                unmatched.discard(closure.name or "a trail without a name")
        if match.closures:
            matches.append(match)
    return matches, sorted(unmatched)


# What to suggest


def _place(at_m: float, part_m: float, length_m: float, points: list[TrailPoint]):
    """ "Clark Point (mile 2.4)", or only the mile when nothing near it has a name."""
    mile = f"mile {at_m / METERS_PER_MILE:.1f}"
    near = [
        (abs(p.distance_m - at_m) + (150 if p.kind == "junction" else 0), p.name)
        for p in points
        if p.kind in PLACE_KINDS and abs(p.distance_m - at_m) <= end_tolerance(part_m)
    ]
    if near:
        return f"{min(near)[1]} ({mile})"
    if at_m <= AT_END_M:
        return "the start of the trail"
    if at_m >= length_m - AT_END_M:
        return f"the end of the trail ({mile})"
    return mile


def _hints_at_part(words: str) -> bool:
    return bool(PART.search(NOT_PART.sub("", words)))


def _whole_sentences(words: str) -> str:
    """As much as fits in a notice, without cutting a sentence."""
    text = ""
    for sentence in re.split(r"(?<=[.!?])\s+", words):
        longer = f"{text} {sentence}".strip()
        if len(longer) > MAX_TEXT_LENGTH:
            break
        text = longer
    return text


def suggest(match: Match, is_exact: bool, points: list[TrailPoint]) -> tuple[str, str]:
    """
    The kind and text of a notice. A closure is only suggested if all of the trail is
    closed and the park's words don't hint at a part. Otherwise it is a caution.
    """
    is_hint = _hints_at_part(match.words)
    open_m = match.length_m - _total(match.parts)
    is_whole = open_m <= min(MAX_OPEN_M, MAX_OPEN_SHARE * match.length_m)
    reason = REASON.search(match.words)
    because = f" {reason[0][0].lower()}{reason[0][1:].strip()}" if reason else ""
    if is_whole and not is_hint:
        return "closure", f"The park has closed this trail{because}."
    if is_hint and (is_whole or not is_exact):
        # The lines say more is closed than the words do, so go by the words
        text = _whole_sentences(match.words)
        if _hints_at_part(text):
            return "caution", text
        return "caution", "Part of this trail is closed. See the park's page for which."
    named = [
        f"from {_place(start, end - start, match.length_m, points)}"
        f" to {_place(end, end - start, match.length_m, points)}"
        for start, end in match.parts
    ]
    more = len(named) - MAX_PARTS_NAMED
    if more > 0:
        named = [*named[:MAX_PARTS_NAMED], "in other places"]
    where = " and ".join([", ".join(named[:-1])] * (len(named) > 1) + named[-1:])
    for text in (f"Closed {where}{because}.", f"Closed {where}."):
        if len(text) <= MAX_TEXT_LENGTH:
            return "caution", text
    return "caution", "Parts of this trail are closed. See the park's page for which."


# Saving suggestions


def _is_same(row: ClosureSuggestion, match: Match) -> bool:
    return (
        (row.names, row.words, row.start_on, row.end_on)
        == (match.names, match.words, match.start_on, match.end_on)
        and len(row.parts) == len(match.parts)
        and all(
            abs(a - b) <= SAME_PART_M
            for old, new in zip(row.parts, match.parts)
            for a, b in zip(old, new)
        )
    )


def _lock(source: Source, session: Session) -> None:
    """Two runs at the same time take turns."""
    key = func.hashtextextended(f"closures:{source.name}", 0)
    session.exec(select(func.pg_advisory_xact_lock(key)))


def _shown_notices(ids: Iterable[Optional[int]], session: Session) -> set[int]:
    """Those of these notices that weren't ended and aren't over."""
    found = session.exec(
        select(TrailNotice.id)
        .join(CanonicalRoute, CanonicalRoute.id == TrailNotice.route_id)
        .where(
            TrailNotice.id.in_({id for id in ids if id}),
            TrailNotice.ended_at.is_(None),
            ~is_over(),
        )
    ).all()
    return set(found)


def save_suggestions(
    source: Source, matches: list[Match], today: date, session: Session
) -> list[str]:
    """What is new, as lines to print. The caller commits."""
    _lock(source, session)
    rows = {
        row.route_id: row
        for row in session.exec(
            select(ClosureSuggestion)
            .where(ClosureSuggestion.source == source.name)
            .order_by(ClosureSuggestion.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        ).all()
    }
    shown = _shown_notices((row.notice_id for row in rows.values()), session)
    # A trail may have been removed since they were compared
    existing = set(
        session.exec(
            select(CanonicalRoute.id).where(
                CanonicalRoute.id.in_({m.trail.id for m in matches})
            )
        ).all()
    )
    said = []
    for match in matches:
        if match.trail.id not in existing:
            continue
        row = rows.pop(match.trail.id, None)
        is_same = row is not None and _is_same(row, match)
        if row and is_same and not row.is_gone:
            row.seen_on = today
            continue
        if row and is_same and row.notice_id in shown:
            # It was missing for a while, and its notice is still there
            row.is_gone, row.status, row.seen_on = False, "published", today
            row.version += 1
            continue
        points = session.exec(
            select(TrailPoint)
            .where(TrailPoint.route_id == match.trail.id)
            .order_by(TrailPoint.distance_m)
        ).all()
        kind, text = suggest(match, source.is_exact, points)
        if row is None:
            row = ClosureSuggestion(
                source=source.name, route_id=match.trail.id, version=0
            )
        row.names, row.words, row.parts = match.names, match.words, match.parts
        row.start_on, row.end_on = match.start_on, match.end_on
        row.kind, row.text = kind, text
        row.source_url = match.closures[0].source_url
        row.seen_on, row.is_gone, row.status = today, False, "pending"
        row.version += 1
        row.decided_at = None
        session.add(row)
        said.append(f"{match.trail.name}: {kind}. {text}")
    for row in rows.values():  # Gone from the park's data
        if row.notice_id not in shown:
            session.delete(row)
        elif not row.is_gone:
            row.is_gone, row.status, row.decided_at = True, "pending", None
            row.version += 1
            name = session.get(CanonicalRoute, row.route_id).name
            said.append(f"{name}: the closure is gone, so its notice may end")
    session.flush()
    return said


def check_source(source: Source, session: Session) -> list[str]:
    """
    Asks a park what is closed, and saves suggestions for an admin. Raises SourceError
    if that failed, having changed nothing.
    """
    closures = read_source(source)
    trails = _trails_near(closures, session)
    session.commit()  # Holds nothing in the database during the slow part
    matches, unmatched = match_closures(closures, trails)
    today = park_closures.now().astimezone(source.time_zone).date()
    said = save_suggestions(source, matches, today, session)
    session.commit()
    if unmatched:
        said.append(f"Closed, but not on our trails: {', '.join(unmatched)}")
    return said


# Answering


def _waiting():
    """An ended notice, or one that is over, needn't be ended."""
    return (
        ClosureSuggestion.status == "pending",
        or_(
            ~ClosureSuggestion.is_gone,
            select(TrailNotice.id)
            .where(
                TrailNotice.id == ClosureSuggestion.notice_id,
                TrailNotice.ended_at.is_(None),
                ~is_over(),
            )
            .correlate(ClosureSuggestion, CanonicalRoute)
            .exists(),
        ),
    )


def waiting_closures(limit: int, session: Session) -> dict:
    """Suggestions for an admin, those that waited longest first."""
    waiting = (
        select(ClosureSuggestion, CanonicalRoute)
        .join(CanonicalRoute, CanonicalRoute.id == ClosureSuggestion.route_id)
        .where(*_waiting())
    )
    total = session.exec(select(func.count()).select_from(waiting.subquery())).one()
    items = []
    for row, trail in session.exec(
        waiting.order_by(ClosureSuggestion.id).limit(limit)
    ).all():
        notices = session.exec(
            select(TrailNotice)
            .where(TrailNotice.route_id == trail.id, TrailNotice.ended_at.is_(None))
            .order_by(TrailNotice.id)
        ).all()
        items.append(
            {
                **row.model_dump(
                    include={"id", "version", "source", "names", "words", "is_gone"}
                    | {"kind", "text", "source_url", "start_on", "end_on", "seen_on"}
                ),
                "trail": {
                    "id": trail.id,
                    "name": trail.name,
                    "length_m": trail.length_m,
                },
                # The one published from it, which an answer changes or ends
                "notice": next(
                    (notice_fields(n) for n in notices if n.id == row.notice_id), None
                ),
                "other_notices": [
                    notice_fields(n) for n in notices if n.id != row.notice_id
                ],
            }
        )
    return {"total": total, "items": items}


def _answered(
    suggestion_id: int, version: int, is_gone: Optional[bool], session: Session
) -> ClosureSuggestion:
    """The suggestion, locked, if it still is what the admin saw."""
    row = session.exec(
        select(ClosureSuggestion)
        .where(ClosureSuggestion.id == suggestion_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).first()
    if not row:
        raise SuggestionError("This closure isn't waiting any more.", 404)
    if row.status != "pending" or is_gone not in (None, row.is_gone):
        raise SuggestionError("This closure was answered already.", 409)
    if row.version != version:
        raise SuggestionError("This closure has changed. Load the page again.", 409)
    row.decided_at = datetime.utcnow()
    return row


def publish_closure(
    suggestion_id: int, version: int, written: NoticeText, session: Session
) -> dict:
    """Add its notice, or change the one it has. The link and day are the check's."""
    row = _answered(suggestion_id, version, False, session)
    fields = NoticeFields(
        **written.model_dump(include=set(NoticeText.model_fields)),
        source_url=row.source_url,
        checked_on=row.seen_on,
    )
    notice = row.notice_id and locked_notice(row.notice_id, session)
    if notice and not notice.ended_at:
        set_fields(notice, fields)
    else:
        notice = new_notice(row.route_id, fields, session)
        row.notice_id = notice.id
    row.status = "published"
    session.commit()
    session.refresh(notice)
    return notice_fields(notice)


def end_closure(suggestion_id: int, version: int, session: Session) -> None:
    """End the notice of a closure that is gone. If it comes back, it is a new one."""
    row = _answered(suggestion_id, version, True, session)
    notice = row.notice_id and locked_notice(row.notice_id, session)
    if notice:
        notice.ended_at = notice.ended_at or datetime.utcnow()
    session.delete(row)
    session.commit()


def dismiss_closure(suggestion_id: int, version: int, session: Session) -> None:
    """Leave the trail as it is, and don't ask again unless the closure changes."""
    _answered(suggestion_id, version, None, session).status = "dismissed"
    session.commit()
