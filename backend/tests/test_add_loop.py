"""Loops put together from mapped ways."""

import pytest

from app import add_loop as command
from app.services.trail_line import TrailLine

VIA = [(-100.0, 40.0), (-100.0, 40.01), (-99.99, 40.01)]


@pytest.fixture(autouse=True)
def straight_ways(monkeypatch):
    monkeypatch.setattr(command, "find_path", lambda a, b, _: [list(a), list(b)])


def test_a_loop_ends_where_it_starts(session):
    route = command.add_loop("Test Loop", VIA, session, aliases=["The Loop"])
    line = TrailLine.of(route.geometry)
    assert route.shape == "loop" and not line.is_one_way
    assert list(line.points[0]) == list(line.points[-1])
    assert route.aliases == "The Loop"


def test_a_name_is_used_once(session):
    command.add_loop("Test Loop", VIA, session)
    with pytest.raises(command.LoopError):
        command.add_loop("Test Loop", VIA, session)


def test_a_gap_in_the_map_is_said(session, monkeypatch):
    monkeypatch.setattr(command, "find_path", lambda a, b, _: None)
    with pytest.raises(command.LoopError, match="point 1"):
        command.add_loop("Test Loop", VIA, session)


def test_legs_that_dont_meet_are_no_loop(session, monkeypatch):
    # The second leg starts on another way, about 80 m off
    def find_path(a, b, _):
        return [[a[0] + 0.001 * (a == VIA[1]), a[1]], list(b)]

    monkeypatch.setattr(command, "find_path", find_path)
    with pytest.raises(command.LoopError, match="point 2"):
        command.add_loop("Test Loop", VIA, session)


def test_points_on_one_spot_are_no_loop(session, monkeypatch):
    monkeypatch.setattr(command, "find_path", lambda a, b, _: [[-100, 40], [-100, 40]])
    with pytest.raises(command.LoopError, match="same spot"):
        command.add_loop("Test Loop", VIA, session)
