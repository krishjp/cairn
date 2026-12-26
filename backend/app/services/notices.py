"""Permits, closures and cautions that hikers should know about before they go."""

import re
from datetime import date, datetime, timedelta
from typing import Annotated, Iterable, Literal, Optional

from pydantic import BaseModel, HttpUrl, StringConstraints, model_validator
from sqlalchemy import DateTime, cast, literal
from sqlalchemy import Date as SqlDate
from sqlmodel import Session, and_, func, or_, select

from app.models.models import CanonicalRoute, ClosureSuggestion, TrailNotice

MAX_TEXT_LENGTH = 300
# A notice checked longer ago than this is due to be checked again
CHECK_AGAIN_DAYS = 30


class NoticeError(ValueError):
    """The message is shown to the admin."""

    def __init__(self, message: str, status: int):
        super().__init__(message)
        self.status = status


class NoticeText(BaseModel):
    """What hikers read. Without dates, a notice holds until it is ended."""

    kind: Literal["permit", "closure", "caution"]
    text: Annotated[
        str,
        StringConstraints(
            strip_whitespace=True, min_length=1, max_length=MAX_TEXT_LENGTH
        ),
    ]
    start_on: Optional[date] = None
    end_on: Optional[date] = None

    @model_validator(mode="after")
    def check_dates(self):
        if self.start_on and self.end_on and self.end_on < self.start_on:
            raise ValueError("The end date is before the start date.")
        return self


class NoticeFields(NoticeText):
    """What an admin writes."""

    source_url: HttpUrl  # Only http and https
    # Always asked for, so that fixing a typo doesn't pass for checking the source
    checked_on: date

    @model_validator(mode="after")
    def check_checked_on(self):
        if self.checked_on > (_now() + timedelta(hours=14)).date():
            raise ValueError("The date it was checked is in the future.")
        return self

    def values(self) -> dict:
        return {**self.model_dump(), "source_url": str(self.source_url)}


def _now() -> datetime:
    return datetime.utcnow()


def _day_at_trail(hours_back: int = 0):
    """
    The day it is where a trail starts, by the sun, for a query that has the trail. That
    is within about two hours of the clocks there, and needs no map of time zones.
    """
    longitude = func.ST_X(func.ST_StartPoint(CanonicalRoute.geometry))
    now = literal(_now() - timedelta(hours=hours_back), DateTime)
    # 15 degrees are an hour
    return cast(now + func.make_interval(0, 0, 0, 0, 0, 0, longitude * 240), SqlDate)


def _in_force():
    """
    For a query that has the notice's trail. A last day gets an hour more, for places
    where the clocks are behind the sun: a closure must not go away before it ends.
    """
    return (
        TrailNotice.ended_at.is_(None),
        or_(TrailNotice.start_on.is_(None), TrailNotice.start_on <= _day_at_trail()),
        or_(TrailNotice.end_on.is_(None), TrailNotice.end_on >= _day_at_trail(1)),
    )


def notice_fields(notice: TrailNotice) -> dict:
    return notice.model_dump(exclude={"route_id", "ended_at"})


def _is_elsewhere(
    section: CanonicalRoute, notice: TrailNotice, closure: Optional[ClosureSuggestion]
) -> bool:
    """
    Whether a notice on the trail is only about a stretch this section doesn't touch.
    That is only known for one that still says what the park's data was turned into.
    """
    return (
        closure is not None
        and notice.kind == closure.kind == "caution"
        and notice.text == closure.text
        and not any(
            start < section.end_m and end > section.start_m
            for start, end in closure.parts
        )
    )


def notices_for(route: CanonicalRoute, session: Session) -> list[dict]:
    """
    The notices in force on a trail, closures first. A section has its trail's too,
    except those known to be about another part.
    """
    order = ["closure", "permit", "caution"]
    rows = session.exec(
        select(TrailNotice, ClosureSuggestion, CanonicalRoute.name)
        .join(CanonicalRoute, CanonicalRoute.id == TrailNotice.route_id)
        .outerjoin(ClosureSuggestion, ClosureSuggestion.notice_id == TrailNotice.id)
        .where(TrailNotice.route_id.in_([route.id, route.parent_id]), *_in_force())
    ).all()
    shown = []
    for notice, closure, trail in sorted(
        rows, key=lambda row: (order.index(row[0].kind), row[0].id)
    ):
        fields = notice_fields(notice)
        if notice.route_id != route.id:
            if _is_elsewhere(route, notice, closure):
                continue
            if re.search(r"\bmile \d", notice.text):
                fields["text"] += f" Miles are along {trail}."
        shown.append(fields)
    return shown


def closed_routes(routes: Iterable[CanonicalRoute], session: Session) -> set[int]:
    """The ids of those that are closed today, or are a section of a closed trail."""
    routes = list(routes)
    ids = {id for r in routes for id in (r.id, r.parent_id) if id}
    closed = set(
        session.exec(
            select(TrailNotice.route_id)
            .join(CanonicalRoute, CanonicalRoute.id == TrailNotice.route_id)
            .where(
                TrailNotice.route_id.in_(ids),
                TrailNotice.kind == "closure",
                *_in_force(),
            )
        ).all()
    )
    return {r.id for r in routes if closed & {r.id, r.parent_id}}


def is_over():
    """Whether a notice's last day has passed, for a query that has its trail."""
    return func.coalesce(TrailNotice.end_on < _day_at_trail(1), False)


def open_notices(session: Session) -> list[dict]:
    """
    Every notice that wasn't ended, also outside its dates, longest unchecked first.

    - `is_shown`: hikers see it today.
    - `is_over`: its last day has passed.
    - `is_due`: someone should read its page again.
    - `seen_on`: the last day the park's own data had its closure. Only for a notice
      that was published from there.
    """
    rows = session.exec(
        select(
            TrailNotice,
            CanonicalRoute.name,
            and_(*_in_force()),
            is_over(),
            _day_at_trail(),
            ClosureSuggestion.seen_on,
        )
        .join(CanonicalRoute, CanonicalRoute.id == TrailNotice.route_id)
        .outerjoin(ClosureSuggestion, ClosureSuggestion.notice_id == TrailNotice.id)
        .where(TrailNotice.ended_at.is_(None))
        .order_by(TrailNotice.checked_on, TrailNotice.id)
    ).all()
    return [
        {
            **notice_fields(notice),
            "trail": {"id": notice.route_id, "name": name},
            "is_shown": shown,
            "is_over": over,
            "is_due": not over and (today - notice.checked_on).days >= CHECK_AGAIN_DAYS,
            "seen_on": seen_on,
        }
        for notice, name, shown, over, today, seen_on in rows
    ]


def new_notice(route_id: int, fields: NoticeFields, session: Session) -> TrailNotice:
    """Not saved yet: the caller commits."""
    if not session.get(CanonicalRoute, route_id):
        raise NoticeError("Trail not found", 404)
    notice = TrailNotice(route_id=route_id, **fields.values())
    session.add(notice)
    session.flush()
    return notice


def add_notice(route_id: int, fields: NoticeFields, session: Session) -> dict:
    notice = new_notice(route_id, fields, session)
    session.commit()
    session.refresh(notice)
    return notice_fields(notice)


def locked_notice(notice_id: int, session: Session) -> Optional[TrailNotice]:
    """Held until the change is saved, or two admins could change it at once."""
    return session.get(
        TrailNotice, notice_id, with_for_update=True, populate_existing=True
    )


def _notice(notice_id: int, session: Session) -> TrailNotice:
    notice = locked_notice(notice_id, session)
    if not notice:
        raise NoticeError("Notice not found", 404)
    return notice


def _open_notice(notice_id: int, session: Session) -> TrailNotice:
    notice = _notice(notice_id, session)
    if notice.ended_at:
        raise NoticeError("This notice was ended. Add a new one instead.", 409)
    return notice


def set_fields(notice: TrailNotice, fields: NoticeFields) -> None:
    for name, value in fields.values().items():
        setattr(notice, name, value)


def edit_notice(notice_id: int, fields: NoticeFields, session: Session) -> dict:
    notice = _open_notice(notice_id, session)
    set_fields(notice, fields)
    session.commit()
    session.refresh(notice)
    return notice_fields(notice)


def check_notice(notice_id: int, session: Session) -> dict:
    """An admin has read its page again today, and it still holds."""
    notice = _open_notice(notice_id, session)
    today = session.exec(
        select(_day_at_trail()).where(CanonicalRoute.id == notice.route_id)
    ).one()
    notice.checked_on = max(notice.checked_on, today)
    session.commit()
    session.refresh(notice)
    return notice_fields(notice)


def end_notice(notice_id: int, session: Session) -> None:
    """Stop showing it from now on. Fine if it was ended already."""
    notice = _notice(notice_id, session)
    notice.ended_at = notice.ended_at or _now()
    session.commit()
