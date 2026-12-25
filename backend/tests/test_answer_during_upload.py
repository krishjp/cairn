"""An admin ends a trail while a hike with a suggestion on it is sent again."""

import threading

from sqlmodel import Session, delete

from app.core.db import engine
from app.models.models import CanonicalRoute, SectionSuggestion, TrailEnd
from app.services import ends, recordings
from tests.test_recording_ids import north, real, sending, uploads  # noqa: F401


def test_an_upload_and_an_admins_answer(real, monkeypatch):  # noqa: F811
    user_id, _, together = real
    with Session(engine) as session:
        route = CanonicalRoute(
            name="Gem Lake Trail", geometry="LINESTRING(7 5, 7 5.05)"
        )
        session.add(route)
        session.flush()
        starts = [{"at": [7.0, 5.0], "name": None}]
        session.add(
            TrailEnd(route_id=route.id, place="Gem Lake", at=[7.0, 5.02], starts=starts)
        )
        session.commit()
        route_id = route.id

    def points(last):
        return [(7.0, y) for _, y in north(0, last)]

    together(sending(points(20)))  # On part of the trail, so it gets a suggestion
    forgotten, locked = threading.Event(), threading.Event()
    match, fit = recordings.match_activity_to_route, ends._fit_sections

    def slow_match(*args, **kwargs):
        forgotten.set()  # The upload has deleted its suggestion
        locked.wait(10)
        return match(*args, **kwargs)

    def slow_fit(*args):
        locked.set()  # The admin's answer has locked the trail
        forgotten.wait(10)
        return fit(*args)

    monkeypatch.setattr(recordings, "match_activity_to_route", slow_match)
    monkeypatch.setattr(ends, "_fit_sections", slow_fit)
    try:
        together(
            sending(points(22)),
            lambda _, session: ends.end_at_place(route_id, (7.0, 5.0), session),
        )
    finally:
        with Session(engine) as session:
            session.exec(
                delete(SectionSuggestion).where(SectionSuggestion.route_id == route_id)
            )
            session.exec(delete(CanonicalRoute).where(CanonicalRoute.id == route_id))
            session.commit()
