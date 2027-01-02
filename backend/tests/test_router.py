from app.services.router import network, routes_to

PATH = {"highway": "path"}
ROAD = {"highway": "residential"}
CLOSED = {"highway": "track", "motor_vehicle": "no", "name": "Forest Road 41"}
TOP = (6.0, 50.05)


def road(at):
    return (ROAD, [(at[0] - 0.01, at[1]), at, (at[0] + 0.01, at[1])])


def test_each_way_up_from_a_road():
    west = [(6.0, 50.0), (5.99, 50.02), TOP]
    east = [(6.03, 50.0), (6.02, 50.02), TOP]
    ways = [
        ({**PATH, "name": "West Trail"}, west),
        (PATH, east),
        road(west[0]),
        road(east[0]),
    ]
    found = routes_to(network(ways, []), TOP)
    assert [r.via for r in found] == ["West Trail", ""]
    assert found[0].points[0] == west[0] and found[0].points[-1] == TOP


def test_the_same_way_begun_further_back_is_not_another():
    path = [(6.0, 50.0), (6.0, 50.02), TOP]
    ways = [(PATH, path), road(path[0]), road(path[1])]
    (route,) = routes_to(network(ways, []), TOP)
    assert route.points[0] == path[1]


def test_past_a_gate_the_ride_ends_where_the_path_leaves_the_road():
    gate, start = (6.0, 50.0), (6.0, 50.03)
    ways = [(CLOSED, [gate, start]), (PATH, [start, TOP]), road(gate)]
    (route,) = routes_to(network(ways, []), TOP)
    assert route.points[0] == start
    assert round(route.ride_m, -2) == 3300 and round(route.walk_m, -2) == 2200


def test_parking_past_a_gate_is_no_start():
    gate, start = (6.0, 50.0), (6.0, 50.03)
    ways = [(CLOSED, [gate, start]), (PATH, [start, TOP]), road(gate)]
    (route,) = routes_to(network(ways, [start]), TOP)
    assert route.ride_m > 3000


def test_no_way_to_a_place_off_the_paths():
    assert routes_to(network([(PATH, [(6.0, 50.0), (6.0, 50.02)])], []), TOP) == []


def test_another_way_that_joins_the_first_is_kept():
    join = (6.0, 50.02)
    top = [join, TOP]
    west, east = [(5.96, 50.0), join], [(6.04, 50.0), join]
    ways = [(PATH, top), (PATH, west), (PATH, east), road(west[0]), road(east[0])]
    assert len(routes_to(network(ways, []), TOP)) == 2


def test_a_good_track_no_road_leads_to_is_no_start():
    track = {"highway": "track", "tracktype": "grade2"}
    path = [(6.0, 50.0), TOP]
    alone = (track, [(6.0, 50.02), (6.01, 50.02)])
    (route,) = routes_to(
        network([(PATH, [*path[:1], (6.0, 50.02), TOP]), alone, road(path[0])], []), TOP
    )
    assert route.points[0] == path[0]
