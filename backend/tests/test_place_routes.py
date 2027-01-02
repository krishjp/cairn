from shapely.geometry import LineString

from app.services.place_hikes import Goal
from app.services.place_routes import is_believable, is_covered, name_of
from app.services.router import Route

POINTS = [(6.0, 50.0), (6.0, 50.01)]
GOAL = Goal("Three Fingers", "peak", POINTS[-1])


def route(names, walk_m=1100.0):
    return Route(POINTS, walk_m, 0.0, names)


def test_names():
    assert name_of(GOAL, route({"Meadow Trail": 900})) == (
        "Three Fingers via Meadow Trail"
    )
    assert name_of(GOAL, route({"Three Fingers summit trail": 900})) == (
        "Three Fingers summit trail"
    )
    assert name_of(GOAL, route({})) == "Three Fingers Trail"


def test_a_short_way_with_no_name_is_a_guess():
    assert not is_believable(route({}))
    assert is_believable(route({}, walk_m=6000))
    assert is_believable(route({"Meadow Trail": 500}))


def test_a_way_along_a_trail_is_that_trail():
    assert is_covered(route({}), [LineString(POINTS)])
    assert not is_covered(route({}), [LineString([(6.0, 50.007), (6.0, 50.01)])])
