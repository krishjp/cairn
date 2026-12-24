"""Joining OSM ways. Coordinates are in steps of about 100 m around (0, 45)."""

import json

import pytest

from app.services.osm import SAMPLE_FILE, osm_element_to_line
from app.services.osm_lines import join_ways, main_ways
from app.services.trail_line import geodesic_length


def P(x, y=0.0):
    return (round(x * 0.00127, 7), round(45 + y * 0.0009, 7))


def W(*xs):
    return [P(*x) if isinstance(x, tuple) else P(x) for x in xs]


def test_reversed_ways_are_turned_round():
    assert join_ways([W(1, 0), W(1, 2), W(3, 2)]) == W(0, 1, 2, 3)


def test_ways_out_of_order_are_sorted():
    line = join_ways([W(4, 6), W(0, 2), W(2, 4)])
    assert line in (W(0, 2, 4, 6), W(6, 4, 2, 0))


def test_small_gap_is_bridged_and_large_one_is_not():
    assert join_ways([W(0, 5), W(5.5, 9)]) == W(0, 5, 5.5, 9)
    assert join_ways([W(0, 5), W(30, 60)]) == W(30, 60)


def test_loop_closes():
    line = join_ways([W((0, 0), (5, 0)), W((5, 5), (5, 0)), W((5, 5), (0, 0))])
    assert line[0] == line[-1] == P(0)
    assert len(line) == 4


def test_branch_keeps_the_longest_way_through():
    # A spur of 2 leaves a line of 10 at its middle vertex
    line = join_ways([W(0, 5, 10), W((5, 0), (5, 2))])
    assert line in (W(0, 5, 10), W(10, 5, 0))


def test_only_main_members_count():
    def member(way, role="", kind="way"):
        points = [{"lon": x, "lat": y} for x, y in way]
        return {"type": kind, "role": role, "geometry": points}

    relation = {
        "members": [
            member(W(0, 1)),
            member(W(0, (0, 50)), "alternative"),
            member(W(0, (0, 9)), "approach"),
            member(W(2, 1), "forward"),
            member(W(1, 0)),  # The same way listed twice
            {"type": "node", "role": "guidepost"},
        ]
    }
    assert main_ways(relation) == [W(0, 1), W(2, 1)]


# Real relations, simplified (© OpenStreetMap contributors, ODbL). Kilometres.
LENGTHS = {
    "John Muir Trail": 337,
    "Four Mile Trail": 7.7,
    "Mist Trail": 4.2,
    "Panorama Trail": 8.8,
    "Pohono Trail": 20.2,
    "Lower Yosemite Fall Trail": 1.6,
    "Yosemite Valley Loop Trail": 32.7,
    "Snow Creek Trail": 14.8,
    "Upper Yosemite Fall Trail": 5.3,
    "Half Dome Trail": 3.2,
    "High Sierra Camp Loop": 76.3,
    "Clouds Rest Trail": 15.2,
    "Dog Lake Trail": 3.2,
}


def test_real_relations_have_sensible_lengths():
    elements = json.loads(SAMPLE_FILE.read_text())["elements"]
    lines = {e["tags"]["name"]: osm_element_to_line(e) for e in elements}
    lengths = {
        name: geodesic_length(line.coords) / 1000 for name, line in lines.items()
    }
    assert lengths == pytest.approx(LENGTHS, rel=0.04)
    for name in ("Yosemite Valley Loop Trail", "High Sierra Camp Loop"):
        assert lines[name].is_ring or lines[name].is_closed


def test_real_relations_have_no_jumps_between_ways():
    for element in json.loads(SAMPLE_FILE.read_text())["elements"]:
        mapped = {
            frozenset(pair) for way in main_ways(element) for pair in zip(way, way[1:])
        }
        coords = list(osm_element_to_line(element).coords)
        jumps = [p for p in zip(coords, coords[1:]) if frozenset(p) not in mapped]
        assert all(geodesic_length(jump) <= 100 for jump in jumps)
