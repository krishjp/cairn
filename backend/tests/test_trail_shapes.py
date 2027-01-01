"""Whether a line is a loop, a path with a loop on it, or a way there and back."""

import numpy as np
import pytest

from app.services.trail_line import TrailLine

M = 1 / 111_195  # Degrees in a metre, near the equator


def line(*points, name=""):
    return TrailLine([(x * M, y * M) for x, y in points], name=name)


def circle(length_m, gap_share):
    """Most of a circle, whose ends are about this share of its length apart."""
    radius = length_m / (2 * np.pi * (1 - gap_share))
    angles = np.linspace(0, 2 * np.pi * (1 - gap_share), 200)
    return [(radius * np.cos(a), radius * np.sin(a)) for a in angles]


def test_a_long_loop_can_miss_a_few_hundred_metres():
    # Franey, 9.3 km with 500 m missing, was shown as a walk there and back
    trail = line(*circle(9300, 0.055), name="Franey")
    assert 300 < trail.gap_m < 600
    assert trail.shape == "loop" and not trail.is_closed


def test_a_long_trail_that_ends_well_away_is_no_loop():
    # Pomponio Canyon ends 281 m from its start, and 116 m above it
    assert line(*circle(3800, 0.074), name="Canyon Trail").shape == "out_and_back"
    assert line(*circle(1800, 0.074), name="Canyon Trail").shape == "loop"


@pytest.mark.parametrize(
    "name,shape",
    [
        ("Cedar Loop", "loop"),
        ("Cedar Trail", "out_and_back"),
        ("Cedar Loop Connector", "out_and_back"),
    ],
)
def test_a_wider_gap_is_one_only_in_a_loop(name, shape):
    assert line(*circle(4000, 0.17), name=name).shape == shape


def test_switchbacks_that_end_above_the_start_are_no_loop():
    # Beacon Rock: 1.3 km of them, ending 180 m from the start
    points = [(0, 0)]
    for i in range(1, 11):
        points += [(110 * (i % 2), 18 * (i - 1)), (110 * (i % 2), 18 * i)]
    trail = line(*points, name="Beacon Rock Trail")
    assert trail.gap_m < 200
    assert trail.shape == "out_and_back"


def test_a_hike_to_a_place_above_its_start_is_no_loop():
    ring = circle(12_000, 0.05)
    assert line(*ring, name="Cable Mountain Trail").shape == "loop"
    to_it = line(*ring, name="Cable Mountain Trail via East Rim Trail")
    assert to_it.shape == "out_and_back"


SQUARE = [(1000, 0), (1500, 0), (1500, 500), (1000, 500)]


def test_an_end_beside_the_path_closes_its_loop():
    for end in ((1000, 0), (1000, 10), (995, 3)):
        trail = line((0, 0), *SQUARE, end)
        assert trail.shape == "lollipop"
        start, stop = trail.inner_loop
        assert stop - start == pytest.approx(2000, abs=20)
    assert line((0, 0), *SQUARE, (1000, 60)).shape == "out_and_back"


def test_a_loop_along_the_way_is_walked_once():
    trail = line((0, 0), *SQUARE, (1000, 0), (1000, -700))
    assert trail.shape == "lollipop"
    assert trail.inner_loop == pytest.approx((1000, 3000), abs=10)


def test_a_way_back_beside_itself_is_no_loop():
    trail = line((0, 0), (2000, 0), (2000, 8), (1200, 8))
    assert trail.shape == "out_and_back"


def test_a_short_path_to_a_loop_is_walked_twice():
    # Grizzly Giant Loop: the gap between its ends is the path to it
    ring = circle(2970, 0.0)
    ring = [(x - ring[0][0] + 217, y) for x, y in ring[:-1]]
    trail = line((0, 0), *ring, ring[0], name="Grizzly Giant Loop Trail")
    assert trail.gap_m < 0.1 * trail.length
    assert trail.shape == "lollipop"


def test_a_loop_that_is_half_mapped():
    half = circle(4000, 0.5)
    assert line(*half, name="Farley Lake Loop Trail").is_open_loop
    assert not line(*half, name="Farley Lake Trail").is_open_loop
    assert not line(*circle(4000, 0.1), name="Farley Lake Loop Trail").is_open_loop


def test_a_first_point_listed_twice_is_no_loop():
    trail = line((0, 0), (0, 0), (900, 0), name="Cedar Loop")
    assert trail.shape == "out_and_back" and trail.is_open_loop


def test_a_small_loop_at_the_start_counts_beside_a_longer_one():
    first = [(0, 0), (0, 300), (-300, 300), (-300, 0), (0, 0)]
    trail = line(*first, *SQUARE, (1000, 0), (1000, -900))
    assert trail.inner_loop[0] > 0 and trail.starts_with_loop
