"""Trails that go on to the viewpoint or waterfall just past their end."""

import pytest
from geoalchemy2.shape import to_shape
from shapely.geometry import LineString, box
from sqlmodel import select

from app.models.models import CanonicalRoute, TrailPoint
from app.services import last_stretch, osm, osm_files
from app.services.approaches import PathNetwork
from app.services.last_stretch import find_stretch, places_in, with_stretch
from app.services.osm_files import _Way
from app.services.trail_line import TrailLine

TRAIL = [(6.0, 50.0), (6.0, 50.01), (6.0, 50.02)]  # 2.2 km
STRETCH = [(6.0, 50.02), (6.001, 50.0205), (6.001, 50.0215)]  # 200 m


def way(id, line, **tags):
    geometry = [{"lon": lon, "lat": lat} for lon, lat in line]
    tags = {"highway": "path", **tags}
    return {"type": "way", "id": id, "tags": tags, "geometry": geometry}


def place(at=STRETCH[-1], **tags):
    tags = tags or {"tourism": "viewpoint", "name": "The Lookout"}
    return {"type": "node", "id": 5, "lon": at[0], "lat": at[1], "tags": tags}


RIM = way(901, TRAIL, name="Rim Trail")
SPUR = way(902, STRETCH)


def found(*ways, places=None, line=TRAIL, name="Rim Trail"):
    places = places_in([place()] if places is None else places)
    network = PathNetwork([RIM, *ways], [])
    return find_stretch(name, LineString(line), places, network)


@pytest.mark.parametrize(
    "tags",
    [
        {"tourism": "viewpoint", "name": "The Lookout"},
        {"waterway": "waterfall", "name": "Rim Falls"},
    ],
)
def test_it_goes_on_to_a_viewpoint_or_waterfall(tags):
    stretch = found(SPUR, places=[place(**tags)])
    assert stretch.points == STRETCH
    assert stretch.place.name == tags["name"]
    whole = with_stretch(LineString(TRAIL), stretch)
    assert list(whole.coords) == [*TRAIL, *STRETCH[1:]]


def test_a_hiking_route_along_the_last_stretch_changes_nothing():
    route = {"type": "relation", "id": 7, "tags": {"name": "Long Route"}}
    route["members"] = [{**SPUR, "ref": 902}]
    places = places_in([place()])
    network = PathNetwork([route, RIM, SPUR], [])
    assert find_stretch("Rim", LineString(TRAIL), places, network).points == STRETCH


def test_what_only_a_route_without_a_name_goes_along_is_not_known_to_be_open():
    route = {"type": "relation", "id": 7, "tags": {"ref": "12"}}
    route["members"] = [{"type": "way", "ref": 902, "geometry": SPUR["geometry"]}]
    assert found(route) is None


FAR = [STRETCH[0], (6.0, 50.0225), STRETCH[-1]]  # 430 m, to the same place


@pytest.mark.parametrize(
    "ways,places",
    [
        ([], None),  # No path
        ([SPUR], []),  # No place
        ([SPUR], [place(tourism="viewpoint")]),  # Without a name
        ([SPUR], [place(natural="peak", name="Rim Peak")]),
        ([SPUR], [place((6.0012, 50.0225))]),  # The path doesn't get there
        ([way(902, STRETCH, name="Lookout Trail")], None),  # Another trail
        ([way(902, FAR)], None),
        # People leave the trail for it before its end
        ([way(902, [TRAIL[1], STRETCH[-1]]), way(903, [TRAIL[1], STRETCH[0]])], None),
        # The trail ends at another one already
        ([SPUR], [place(), place(TRAIL[-1])]),
    ],
)
def test_no_guesses(ways, places):
    assert found(*ways, places=places) is None


@pytest.mark.parametrize(
    "tags", [{"highway": "track"}, {"highway": "service", "motor_vehicle": "no"}]
)
def test_along_a_car_track_only_if_named_after_the_place(tags):
    track = way(902, STRETCH, **tags)
    assert found(track) is None
    assert found(track, name="The Lookout Trail").points == STRETCH


@pytest.mark.parametrize("footway", ["sidewalk", "crossing"])
def test_never_along_a_pavement(footway):
    pavement = way(902, STRETCH, highway="footway", footway=footway)
    for name in ("Rim Trail", "The Lookout Trail"):
        assert found(pavement, name=name) is None


@pytest.mark.parametrize("forks", [2, 3])
def test_not_past_many_forks(forks):
    line = [STRETCH[0], (6.0003, 50.0202), (6.0006, 50.0204), (6.0008, 50.0205)]
    line += STRETCH[1:]
    sides = [
        way(910 + i, [at, (at[0] + 0.001, at[1] - 0.001)])
        for i, at in enumerate(line[1 : 1 + forks])
    ]
    stretch = found(way(902, line), *sides)
    assert (stretch is None) == (forks > 2)
    assert found(way(902, line), *sides, name="The Lookout Trail")


def test_another_path_through_the_place_changes_nothing():
    at = (6.001, 50.0216)  # 11 m past the end of the path
    crossing = way(903, [at, (6.003, 50.0216)], name="Other Path")
    assert found(SPUR, crossing, places=[place(at)]).points == STRETCH


def test_a_name_within_another_word_is_not_the_trails():
    track = way(902, STRETCH, highway="track")
    arch = [place(tourism="viewpoint", name="Arch")]
    assert found(track, places=arch, name="Larch Trail") is None
    assert found(track, places=arch, name="Arch Trail")


def test_what_the_trail_had_is_kept_only_along_the_same_ground():
    whole = LineString([*TRAIL, *STRETCH[1:]])
    more = LineString([TRAIL[0], (6.0, 50.005), *TRAIL[1:]])
    kept = list(last_stretch.as_before(more, whole).coords)
    assert kept == [*more.coords, *STRETCH[1:]]
    moved = LineString([TRAIL[0], (6.001, 50.01), TRAIL[2]])
    assert last_stretch.as_before(moved, whole).equals(moved)


def test_what_the_map_takes_off_a_trail_stays_off(session):
    load(session, RIM)
    shorter = way(901, [*TRAIL[:2], (6.0, 50.0185)], name="Rim Trail")
    osm.import_trails([shorter], None, session)
    (trail,) = session.exec(select(CanonicalRoute)).all()
    assert list(to_shape(trail.geometry).coords)[-1] == (6.0, 50.0185)


def test_a_place_of_the_same_name_further_back_stays(session, map_file):
    trail = load(session, RIM)
    for at in (1668, 2200):
        session.add(
            TrailPoint(
                route_id=trail.id, name="The Lookout", kind="viewpoint", distance_m=at
            )
        )
    session.commit()
    assert len(last_stretch.add_stretches(session)) == 1
    kept = sorted(p.distance_m for p in session.exec(select(TrailPoint)))
    assert kept[0] == pytest.approx(1668) and len(kept) == 2


@pytest.mark.parametrize(
    "tags,is_one",
    [
        ({"highway": "service", "motor_vehicle": "no", "name": "Dam Road"}, True),
        ({"highway": "path", "name": "Rim Trail"}, True),
        ({"highway": "path", "foot": "no"}, False),
        ({"highway": "residential", "name": "Main Street"}, False),
    ],
)
def test_where_another_way_can_leave(tags, is_one):
    assert osm_files.is_walked(tags) == is_one


def test_one_that_the_trail_leads_past_is_not_its_end():
    line = [*TRAIL[:2], (6.001, 50.0215), TRAIL[2]]
    assert found(SPUR, line=line) is None


def test_not_from_a_loop_or_a_trail_as_short_as_the_way_on():
    loop = [TRAIL[2], (6.0, 50.01), (6.01, 50.01), TRAIL[2]]
    assert found(SPUR, line=loop) is None
    assert found(SPUR, line=[(6.0, 50.018), TRAIL[2]]) is None
    for name in ("Rim Loop Trail", "Rim Loop Trail VIA Creek Trail"):
        assert found(SPUR, name=name) is None  # With a gap on the map
    assert found(SPUR, name="Rim Trail via Creek Loop")


def load(session, *elements, context=(), known=True):
    network = PathNetwork([*elements, SPUR], []) if known else None
    osm.import_trails(
        list(elements), list(context) if known else None, session, network
    )
    (trail,) = session.exec(select(CanonicalRoute)).all()
    return trail


def test_imports_add_it_every_time(session):
    before = load(session, RIM)
    id, length = before.id, before.length_m
    for _ in range(2):
        trail = load(session, RIM, context=[place()])
        assert trail.id == id
        assert trail.length_m == pytest.approx(length + 202, abs=3)
        (point,) = session.exec(select(TrailPoint)).all()
        assert point.name == "The Lookout"
        assert point.distance_m == pytest.approx(trail.length_m)
    # The server that tells where paths go didn't answer
    trail = load(session, RIM, known=False)
    assert trail.length_m == pytest.approx(length + 202, abs=3)
    # The place is gone from the map
    assert load(session, RIM).length_m == pytest.approx(length)


def test_a_place_with_the_trails_name_keeps_it_there(session):
    named = way(901, TRAIL, name="The Lookout")
    length = load(session, named, context=[place()]).length_m
    (point,) = session.exec(select(TrailPoint)).all()
    assert (point.name, point.distance_m) == ("The Lookout", pytest.approx(length))
    # The server that tells where paths go didn't answer
    assert load(session, named, known=False).length_m == pytest.approx(length)


@pytest.mark.parametrize("starts", [[TRAIL[0], TRAIL[-1]], [TRAIL[-1]]])
def test_a_new_trail_goes_toward_the_place_if_people_can_start_there(session, starts):
    down = way(901, TRAIL[::-1], name="Rim Trail")
    access = [
        {"type": "node", "id": i, "lon": at[0], "lat": at[1]}
        for i, at in enumerate(starts)
    ]
    for _ in range(2):
        network = PathNetwork([down, SPUR], access)
        osm.import_trails([down], [place()], session, network)
        (trail,) = session.exec(select(CanonicalRoute)).all()
        line = list(to_shape(trail.geometry).coords)
        assert line == ([*TRAIL, *STRETCH[1:]] if len(starts) > 1 else TRAIL[::-1])


def test_a_trail_we_have_is_not_turned_round_for_it(session):
    down = way(901, TRAIL[::-1], name="Rim Trail")
    load(session, down)
    access = [{"type": "node", "id": 1, "lon": x, "lat": y} for x, y in TRAIL[::2]]
    network = PathNetwork([down, SPUR], access)
    osm.import_trails([down], [place()], session, network)
    (trail,) = session.exec(select(CanonicalRoute)).all()
    assert list(to_shape(trail.geometry).coords) == TRAIL[::-1]


@pytest.fixture
def map_file(monkeypatch, tmp_path):
    (tmp_path / "here.poly").touch()
    (tmp_path / "here.osm.pbf").touch()
    monkeypatch.setattr(osm_files, "MAPS", tmp_path)
    monkeypatch.setattr(osm_files, "read_outline", lambda _: box(5, 49, 7, 51))
    monkeypatch.setattr(last_stretch, "_places_of", lambda _: places_in([place()]))
    ways = [
        _Way(id, tags, [], line, LineString(line))
        for id, line, tags in (
            (901, TRAIL, RIM["tags"]),
            (902, STRETCH, SPUR["tags"]),
        )
    ]
    monkeypatch.setattr(osm_files, "ways_within", lambda *_: ways)


def test_the_command_does_the_same_as_an_import(session, map_file):
    trail = load(session, RIM)
    # Seen from the trail before, where it came nearest
    point = TrailPoint(
        route_id=trail.id, name="The Lookout", kind="viewpoint", distance_m=2200
    )
    session.add(point)
    session.commit()
    old = trail.length_m
    assert last_stretch.add_stretches(session, only=[trail.id + 1]) == []
    (found,) = last_stretch.add_stretches(session, dry_run=True)
    assert (found.route_id, found.stretch.points) == (trail.id, STRETCH)
    assert trail.length_m == old
    assert len(last_stretch.add_stretches(session)) == 1
    session.refresh(trail)
    line = list(to_shape(trail.geometry).coords)
    assert line == [*TRAIL, *STRETCH[1:]]
    assert trail.length_m == TrailLine.of(trail.geometry).length
    (point,) = session.exec(select(TrailPoint)).all()
    assert point.distance_m == pytest.approx(trail.length_m)
    assert last_stretch.add_stretches(session) == []  # Nothing left to do
    again = load(session, RIM, context=[place()])
    assert list(to_shape(again.geometry).coords) == line


@pytest.mark.parametrize(
    "tags,is_one",
    [
        ({"highway": "path"}, True),
        ({"highway": "track", "motor_vehicle": "no"}, True),
        ({"highway": "path", "name": "Rim Trail"}, False),
        ({"highway": "path", "access": "private"}, False),
        ({"highway": "path", "access": "private", "foot": "yes"}, True),
        ({"highway": "path", "access": "yes", "foot": "no"}, False),
        ({"highway": "residential"}, False),
    ],
)
def test_the_paths_it_can_go_along(tags, is_one):
    assert osm_files.is_link(tags) == is_one
