"""Two admins at the same notice, one of them a moment later than the other."""

import threading
from datetime import date, datetime

import pytest
from sqlmodel import Session, delete

from app.core.db import engine
from app.models.models import CanonicalRoute, ClosureSuggestion, TrailNotice
from app.services import closures, notices

FIELDS = notices.NoticeFields(
    kind="closure",
    text="Closed after a fire.",
    source_url="https://www.example.gov/closures",
    checked_on=date(2026, 7, 1),
)


@pytest.fixture
def notice():
    """Saved for real, so that two connections can see it."""
    with Session(engine) as session:
        route = CanonicalRoute(name="Race Trail", geometry="LINESTRING(8 5, 8 5.05)")
        session.add(route)
        session.flush()
        route_id = route.id
        notice_id = notices.add_notice(route_id, FIELDS, session)["id"]
    yield route_id, notice_id
    with Session(engine) as session:  # Its notices and suggestions go with it
        session.exec(delete(CanonicalRoute).where(CanonicalRoute.id == route_id))
        session.commit()


def while_ending(notice_id, action):
    """What `action` does when it comes while the notice is being ended."""
    result = {}

    def later():
        with Session(engine) as session:
            try:
                result["value"] = action(session)
            except notices.NoticeError as error:
                result["error"] = error.status

    with Session(engine) as first:
        notices._notice(notice_id, first).ended_at = datetime.utcnow()
        first.flush()
        thread = threading.Thread(target=later)
        thread.start()
        thread.join(1)
        first.commit()
    thread.join(10)
    return result


def test_an_edit_does_not_change_a_notice_that_is_being_ended(notice):
    _, notice_id = notice
    new = FIELDS.model_copy(update={"text": "Open again."})

    result = while_ending(
        notice_id, lambda session: notices.edit_notice(notice_id, new, session)
    )

    assert result == {"error": 409}
    with Session(engine) as session:
        assert session.get(TrailNotice, notice_id).text == FIELDS.text


def test_publishing_over_a_notice_that_is_being_ended_adds_a_new_one(notice):
    route_id, notice_id = notice
    with Session(engine) as session:
        row = ClosureSuggestion(
            source="test",
            route_id=route_id,
            status="pending",
            kind="closure",
            names="Race Trail",
            words="Closed.",
            text="Still closed.",
            parts=[],
            source_url="https://www.example.gov/closures",
            seen_on=date(2026, 7, 2),
            is_gone=False,
            notice_id=notice_id,
        )
        session.add(row)
        session.commit()
        suggestion_id, version = row.id, row.version
    written = notices.NoticeText(kind="closure", text="Still closed.")

    result = while_ending(
        notice_id,
        lambda session: closures.publish_closure(
            suggestion_id, version, written, session
        ),
    )

    assert result["value"]["id"] != notice_id
    with Session(engine) as session:
        assert session.get(TrailNotice, notice_id).text == FIELDS.text
