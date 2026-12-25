"""What a park says is closed on a trail, when the trail's line changes afterwards."""

from datetime import datetime

import pytest
from geoalchemy2.shape import from_shape
from shapely.geometry import LineString

from app.models.models import (
    CanonicalRoute,
    ClosureSuggestion,
    TrailApproach,
    TrailNotice,
)
from app.services import approaches
from app.services.approaches import ApproachError
from app.services.closures import waiting_closures
from app.services.notices import notices_for
from app.services.sections import get_or_create_section
from app.services.trail_line import TrailLine
from app.services.turning import turn_round

LINE = [(6.0, 50.0 + i * 0.01) for i in range(8)]  # 7.8 km north
START_OF_WAY = (6.03, 50.0)  # 2.1 km east of its start
TEXT = "Part of this trail is closed. See the park's page for which."


@pytest.fixture
def trail(session):
    line = LineString(LINE)
    route = CanonicalRoute(
        name="Lake Trail",
        geometry=from_shape(line, 4326),
        length_m=TrailLine.of(line).length,
    )
    session.add(route)
    session.flush()
    way = {"start": "Road", "via": None, "length_m": 2150.0}
    way["line"] = [list(START_OF_WAY), list(LINE[0])]
    session.add(
        TrailApproach(route_id=route.id, status="pending", ways=[way], missing_share=1)
    )
    session.flush()
    return route


def closed(session, trail, text=TEXT, status="published"):
    """The first 1.9 km, which a park says are closed."""
    today = datetime.utcnow().date()
    notice = None
    if status == "published":
        notice = TrailNotice(
            route_id=trail.id,
            kind="caution",
            text=text,
            source_url="https://example.org/",
            checked_on=today,
        )
        session.add(notice)
        session.flush()
    session.add(
        ClosureSuggestion(
            source="Park",
            route_id=trail.id,
            names="Lake Trail",
            words="Closed",
            parts=[[0.0, 1900.0]],
            kind="caution",
            text=text,
            source_url="https://example.org/",
            seen_on=today,
            status=status,
            notice_id=notice and notice.id,
        )
    )
    session.flush()


def test_turned_round(session, trail):
    """The section on the closed part said nothing about it any more."""
    section, _ = get_or_create_section(trail.id, 0, 2000, None, session)
    closed(session, trail)
    assert len(notices_for(section, session)) == 1

    assert turn_round(trail, session)

    session.expire_all()
    assert section.start_m > 5000
    assert len(notices_for(section, session)) == 1


def test_given_a_way_to_its_start(session, trail):
    section, _ = get_or_create_section(trail.id, 0, 2000, None, session)
    closed(session, trail)

    approaches.start_at(trail.id, START_OF_WAY, session)

    session.expire_all()
    assert section.start_m > 2000
    assert len(notices_for(section, session)) == 1


@pytest.mark.parametrize("change", ["turned", "started elsewhere"])
def test_an_open_suggestion_gives_no_old_miles(session, trail, change):
    """An admin who publishes it names the wrong part of the trail."""
    text = "Closed from the start of the trail to mile 1.2."
    closed(session, trail, text=text, status="pending")

    if change == "turned":
        assert turn_round(trail, session)
    else:
        approaches.start_at(trail.id, START_OF_WAY, session)

    session.expire_all()
    (shown,) = waiting_closures(10, session)["items"]
    assert shown["text"] != text and shown["version"] == 2


def test_a_mile_marker_and_a_way_to_the_start(session, trail):
    """Turning a trail is refused then. Adding 1.3 miles before mile 1 wasn't."""
    notice = {"kind": "caution", "text": "Bridge out at mile 1.0"}
    notice.update(source_url="https://example.org/", checked_on=datetime.utcnow())
    session.add(TrailNotice(route_id=trail.id, **notice))
    session.flush()

    with pytest.raises(ApproachError, match="mile"):
        approaches.start_at(trail.id, START_OF_WAY, session)


def test_default_section_names_follow_a_new_start(session, trail):
    section, _ = get_or_create_section(trail.id, 0, 2000, None, session)
    assert section.name == "Lake Trail, mile 0.0 to 1.2"

    approaches.start_at(trail.id, START_OF_WAY, session)

    session.expire_all()
    assert section.name == "Lake Trail, mile 1.3 to 2.6"
