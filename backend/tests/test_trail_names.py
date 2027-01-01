"""One trail under two spellings, and different trails that look alike."""

import pytest

from app.services.trail_names import (
    have_same_name,
    is_loop_name,
    name_via,
    without_via,
)


@pytest.mark.parametrize(
    "a,b",
    [
        ("Mt. Storm King Trail", "Mount Storm King Trail"),
        ("Ciénega Trail", "Cienega Trail"),
        ("Squak Mtn Access Trail", "Squak Mountain Access Trail"),
        ("1777 E Trail", "1777 East Trail"),
        ("Hiking & Riding Trail", "Hiking and Riding Trail"),
        ("Vultee Arch Trail", "Vultee Arch Trail #22"),
        ("Quemazon Trail (287)", "Quemazon Trail"),
        ("Trail #401", "Trail 401"),
        ("Flat Top", "Flattop Trail"),
    ],
)
def test_one_trail(a, b):
    assert have_same_name(a, b) and have_same_name(b, a)


@pytest.mark.parametrize(
    "a,b",
    [
        ("Slide Peak Route #1", "Slide Peak Route #2"),
        ("Trail #401", "Trail #402"),
        ("Trail #401", "Trail"),
        ("Rim Trail", "East Rim Trail"),
        ("Rim Trail (East)", "Rim Trail"),
    ],
)
def test_two_trails(a, b):
    assert not have_same_name(a, b)


def test_a_way_after_a_bracket():
    assert without_via("Quemazon Trail (287) via Mesa") == "Quemazon Trail (287)"
    # Nobody goes to a trail by that trail
    way = {"via": "Quemazon Trail", "start": "Unnamed road"}
    assert name_via("Quemazon Trail (287)", way) == "Quemazon Trail (287)"


def test_loop_names():
    assert is_loop_name("Ozette Loop") and is_loop_name("Treasure Loop Trail")
    assert not is_loop_name("Peak Trail via Pond Loop")
    assert not is_loop_name("Pond Loop Connector")
