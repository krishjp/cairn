"""Trails to places that only paths without a name lead to."""

from types import SimpleNamespace

import pytest
from shapely.geometry import LineString
from sqlmodel import select

from app import add_place_trails

from app.models.models import CanonicalRoute, ImportedArea
from app.services import osm
from app.services.osm_files import FileAnswers
from app.services.place_trails import place_id, place_trails
from app.services.trail_line import TrailLine

RIDGE = [(6.0, 50.0), (6.0, 50.01), (6.0, 50.02)]  # A named trail, 2.2 km
SPUR = [(6.0, 50.02), (6.01, 50.02), (6.012, 50.02)]  # 860 m on from its end


def way(id, line, **tags):
    geometry = [{"lon": lon, "lat": lat} for lon, lat in line]
    return {
        "type": "way",
        "id": id,
        "geometry": geometry,
        "tags": {"highway": "path", **tags},
    }


def place(at=SPUR[-1], id=5, **tags):
    tags = tags or {"natural": "peak", "name": "West Top"}
    return {"type": "node", "id": id, "lon": at[0], "lat": at[1], "tags": tags}


def made(
    ways=(way(902, SPUR),),
    places=(place(),),
    trails=(("Ridge", RIDGE),),
    starts=(SPUR[0],),
):
    lines = [(name, LineString(line)) for name, line in trails]
    return place_trails(places, ways, lines, set(starts))


def test_a_trail_goes_from_a_road_to_the_place():
    (trail,) = made()
    assert trail["tags"] == {"name": "West Top"}
    assert place_id(trail) == 5
    assert [m["ref"] for m in trail["members"]] == [902]
    assert TrailLine.of(osm.osm_element_to_line(trail)).length == pytest.approx(
        860, abs=10
    )


def test_none_that_starts_out_on_another_trail():
    assert made(trails=())
    assert not made(starts=())


def test_a_dead_end_beside_the_place_is_passed_over():
    # Nearer the place than the path there, and on nothing else
    stub = way(903, [(SPUR[-1][0], SPUR[-1][1] + 0.00004), (6.03, 50.03)])
    assert made(ways=(way(902, SPUR), stub))


def test_a_degree_east_is_shorter_than_one_north():
    # 200 m north of the place, which a circle in degrees would take for within 150
    north = [(SPUR[-1][0] - 0.001, SPUR[-1][1] + 0.0018)]
    north.append((SPUR[-1][0] + 0.001, north[0][1]))
    assert made(trails=(("Ridge", RIDGE), ("North", north)))


@pytest.mark.parametrize(
    "case",
    [
        {"places": [place(natural="peak", name="3,044")]},
        {"places": [place(natural="saddle", name="West Gap")]},
        {"ways": [way(902, SPUR, informal="yes")]},
        {"ways": [way(902, SPUR, highway="footway")]},
        {"ways": [way(902, SPUR, footway="crossing")]},
        {"ways": [way(902, SPUR, highway="track")]},
        {"ways": [way(902, SPUR, trail_visibility="no")]},
        # A trail is there already, or stops a little short of the place it is named for
        {"trails": [("Ridge", RIDGE), ("Other", SPUR)]},
        {
            "trails": [
                ("Ridge", RIDGE),
                ("West Top Trail", [(6.018, 50.02), (6.02, 50.02)]),
            ]
        },
        {"places": [place((6.012, 50.021))]},  # No path gets there
        {
            "ways": [way(902, [SPUR[0], (6.002, 50.02)])],
            "places": [place((6.002, 50.02))],
        },
    ],
)
def test_no_guesses(case):
    assert made(**case) == []


def test_a_place_on_the_way_to_a_further_one_gets_none_of_its_own():
    on_the_way = place(SPUR[1], id=6, natural="peak", name="Little Top")
    (trail,) = made(places=[on_the_way, place()])
    assert trail["tags"]["name"] == "West Top"


def test_importing_again_keeps_the_trail(session):
    (trail,) = made()
    ids = []
    for _ in range(2):
        osm.import_trails([trail], None, session)
        (route,) = session.exec(select(CanonicalRoute)).all()
        ids.append((route.id, route.osm_id, route.name))
    assert ids[0] == ids[1] == (ids[0][0], trail["id"], "West Top")


def test_the_command_adds_those_of_imported_areas_once(session, monkeypatch, capsys):
    (trail,) = made()
    found = FileAnswers([], [], [], [], [])
    monkeypatch.setattr(add_place_trails, "trails_to_places", lambda *_: [trail])
    monkeypatch.setattr(add_place_trails, "find_map", lambda _: "here")
    monkeypatch.setattr(add_place_trails, "read_map", lambda *_: found)
    for south in (49, 50):
        session.merge(ImportedArea(south=south, west=5, north=51, east=7))
    session.commit()
    assert add_place_trails.add_place_trails(session, dry_run=True) == 1
    assert session.exec(select(CanonicalRoute)).all() == []
    assert add_place_trails.add_place_trails(session) == 1
    assert add_place_trails.add_place_trails(session) == 1
    (route,) = session.exec(select(CanonicalRoute)).all()
    assert route.name == "West Top"
    assert "West Top" in capsys.readouterr().out


def test_an_area_that_cannot_be_read_drops_no_other_trail(session, monkeypatch):
    (far,) = made()
    short = {**far, "id": far["id"] - 1, "at": SPUR[1]}
    trails = {"49.0,5.0,49.25,5.25": [far], "50.75,5.0,51.0,5.25": [short]}

    def read(_, bbox, __):
        if bbox.startswith("49"):
            raise add_place_trails.MapFileError("No")
        return FileAnswers([], [], [], [], [])

    monkeypatch.setattr(
        add_place_trails, "trails_to_places", lambda _, b: trails.get(b, [])
    )
    monkeypatch.setattr(add_place_trails, "find_map", lambda _: "here")
    monkeypatch.setattr(add_place_trails, "read_map", read)
    for south in (49, 50):
        session.merge(ImportedArea(south=south, west=5, north=51, east=7))
    session.commit()
    # The far one passes the short one's place, but wasn't saved
    assert add_place_trails.add_place_trails(session) == 1
    (route,) = session.exec(select(CanonicalRoute)).all()
    assert route.osm_id == short["id"]


def test_a_big_area_is_read_in_pieces():
    assert add_place_trails.pieces("34.0,-118.0,34.25,-117.75") == [
        "34.0,-118.0,34.25,-117.75"
    ]
    pieces = add_place_trails.pieces("33.5,-118.7,34.6,-117.5")
    assert len(pieces) == 25
    # A piece is not cut again
    assert all(add_place_trails.pieces(piece) == [piece] for piece in pieces)


def test_a_piece_that_fails_does_not_stop_the_rest(monkeypatch, capsys):
    ran = []

    def run(command, **_):
        ran.append(command[3].removeprefix("--bbox="))
        code = -9 if len(ran) == 1 else 0
        return SimpleNamespace(returncode=code, stdout="7 | Falls | 1 mi\n")

    monkeypatch.setattr(add_place_trails.subprocess, "run", run)
    boxes = add_place_trails.pieces("34.0,-118.0,34.5,-117.5")
    assert add_place_trails._each_apart(boxes, dry_run=True) == boxes[:1]
    assert ran == boxes
    # Found by every piece, and listed once
    assert capsys.readouterr().out.count("7 | Falls") == 1


def test_one_saved_before_still_counts_as_passing(session, monkeypatch):
    (far,) = made()
    short = {**far, "id": far["id"] - 1, "at": SPUR[1]}
    osm.import_trails([far], None, session)
    monkeypatch.setattr(add_place_trails, "trails_to_places", lambda *_: [short])
    monkeypatch.setattr(add_place_trails, "find_map", lambda _: "here")
    box = "50.0,6.0,50.25,6.25"
    assert add_place_trails.add_place_trails(session, True, box) == 0
