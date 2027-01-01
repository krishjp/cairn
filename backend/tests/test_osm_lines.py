"""Joining OSM ways. Coordinates are in steps of about 100 m around (0, 45)."""

import json

import pytest

from app.services.osm import SAMPLE_FILE, osm_element_to_line, with_named_trails
from app.services.osm_lines import join_ways, main_ways, named_trails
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
    # Also over a small gap, without moving where it starts
    line = join_ways([W((0, 0), (5, 0)), W((5.5, 0), (5, 5), (0, 0))])
    assert line[0] == line[-1] == P(0) and len(line) == 5


def test_branch_keeps_the_longest_way_through():
    # A spur of 2 leaves a line of 10 at its middle vertex
    line = join_ways([W(0, 5, 10), W((5, 0), (5, 2))])
    assert line in (W(0, 5, 10), W(10, 5, 0))


def test_the_line_never_jumps_back_to_a_branch():
    # The third way starts 50 m before the end of the second, where the line has passed
    line = join_ways([W(0, 5), W(5, 9.5, 10), W(9.5, (9.5, 20))])
    assert line in (W(0, 5, 9.5, (9.5, 20)), W((9.5, 20), 9.5, 5, 0))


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


def path(id, name, way, **tags):
    points = [{"lon": x, "lat": y} for x, y in way]
    return {"type": "way", "id": id, "tags": {"name": name, **tags}, "geometry": points}


def test_paths_with_one_name_become_one_trail():
    trails = named_trails(
        [path(7, "Boat Trail", W(4, 8)), path(5, "Boat Trail", W(0, 4))], []
    )
    assert [t["id"] for t in trails] == [-5]
    assert list(osm_element_to_line(trails[0]).coords) == W(0, 4, 8)


def test_same_name_far_away_is_another_trail():
    ways = [path(1, "Ridge Trail", W(0, 8)), path(2, "Ridge Trail", W(500, 508))]
    assert [t["id"] for t in named_trails(ways, [])] == [-1, -2]


def test_paths_that_are_not_trails_are_left_out():
    route = {
        "tags": {"name": "Long Trail"},
        "members": [{"type": "way", "ref": 4, "role": ""}],
    }
    ways = [
        path(1, "Private Road", W(0, 8), access="private"),
        path(2, "Main Street", W(0, 8), footway="sidewalk"),
        path(3, "Short Path", W(0, 1)),
        path(4, "Long Trail", W(0, 8)),  # Has a hiking route already
        path(5, "", W(0, 8)),
    ]
    assert named_trails(ways, [route]) == []


def test_paths_of_a_route_in_another_spelling_are_that_route():
    """Mount Storm King was two trails, of nearly the same line."""
    ways = [path(7, "Mt. Storm King Trail", W(0, 10))]
    route = {
        "type": "relation",
        "id": 1,
        "tags": {"name": "Mount Storm King Trail"},
        "members": [{"type": "way", "ref": 7, "role": ""}],
    }
    assert named_trails(ways, [route]) == []
    guidepost = {**route, "members": [{"type": "node", "ref": 7}]}
    assert len(named_trails(ways, [guidepost])) == 1
    route["tags"]["name"] = "Mount Angeles Trail"
    assert [trail["id"] for trail in named_trails(ways, [route])] == [-7]


def test_a_single_way_is_rarely_a_trail():
    def way(id, *xs):
        points = [{"lon": x, "lat": y} for x, y in W(*xs)]
        return {"type": "way", "id": id, "geometry": points, "tags": {}}

    members = [{"type": "way", "ref": 2}, {"type": "node", "ref": 4}]
    route = {"type": "relation", "id": 1, "members": members}
    short, of_route, named, trail = (
        way(1, 0, 3),
        way(2, 0, 9),
        way(3, 0, 9),
        way(4, 0, 9),
    )
    found = with_named_trails(
        [route, short, of_route, named, trail],
        [path(3, "Short Path", W(0, 3))],
        "44,-1,46,1",
    )
    assert [(each["type"], each["id"]) for each in found] == [
        ("relation", 1),
        ("way", 4),
    ]


def test_pieces_spelled_another_way_go_on_as_one_trail():
    ways = [
        path(7, "Stewart", W(0, 600)),
        path(5, "Stewart Trail", W(600, 2000)),
        path(9, "Stewart Trail", W(2000, 2300)),
    ]
    (trail,) = named_trails(ways, [])
    assert (trail["id"], trail["tags"]["name"]) == (-5, "Stewart Trail")
    assert [member["ref"] for member in trail["members"]] == [5, 7, 9]
    # Not a branch of it, one beside it, or two numbers
    branch = path(7, "Stewart", [P(1000), P(1000, 600)])
    beside = path(7, "Stewart", [P(700, 0.5), P(1900, 0.5)])
    for other in (branch, beside):
        assert len(named_trails([other, *ways[1:]], [])) == 2
    numbers = [
        path(1, "Peak Trail #1", W(0, 600)),
        path(2, "Peak Trail", W(600, 2000)),
        path(3, "Peak Trail #2", W(2000, 2700)),
    ]
    found = named_trails(numbers, [])
    assert len(found) == 2
    assert not any(len(trail["members"]) == 3 for trail in found)


def test_spellings_stay_apart_if_the_whole_would_miss_an_end():
    # A longer way round goes through both, but without the last 500 m of the second
    a, junction, b, c, d = P(-10), P(0), P(0, 9), P(8), P(13)
    ways = [
        path(1, "Creek", [a, junction]),
        path(2, "Creek", [junction, b]),
        path(3, "Creek", [junction, c]),
        path(4, "Creek Trail", [b, c, d]),
    ]
    found = named_trails(ways, [])
    assert sorted(len(trail["members"]) for trail in found) == [1, 3]


def test_a_short_piece_goes_on_from_its_trail():
    ways = [path(1, "Creek Trail", W(0, 3.5)), path(2, "Creek", W(3.5, 4.5))]
    (trail,) = named_trails(ways, [])
    assert geodesic_length(join_ways(main_ways(trail))) == pytest.approx(450, abs=5)


def test_a_number_in_another_name_counts():
    first = path(7, "Creek Trail #1", W(0, 8))
    other = path(8, "Creek Trail", W(8, 14), alt_name="Creek Trail #2")
    assert len(named_trails([first, other], [])) == 2
    other["tags"]["alt_name"] = "Creek Trail #1"
    assert len(named_trails([first, other], [])) == 1
    route = {"members": [{"type": "way", "ref": 7}]}
    route["tags"] = {"name": "Creek Trail", "alt_name": "Creek Trail #2"}
    assert len(named_trails([first], [route])) == 1
    route["tags"]["alt_name"] = "Creek Trail #1"
    assert named_trails([first], [route]) == []


def test_a_joined_trail_keeps_the_numbers_of_its_pieces():
    ways = [
        path(1, "Creek", W(0, 6), alt_name="Old Road"),
        path(2, "Creek Trail", W(6, 14), alt_name="Creek Trail #1"),
    ]
    (trail,) = named_trails(ways, [])
    assert trail["tags"]["name"] == "Creek Trail"
    assert trail["tags"]["alt_name"] == "Old Road;Creek Trail #1;Creek"
