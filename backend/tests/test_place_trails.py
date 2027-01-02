"""Trails to places that only paths without a name lead to."""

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
    ways=(way(902, SPUR),), places=(place(),), trails=(("Ridge", RIDGE),), starts=()
):
    lines = [(name, LineString(line)) for name, line in trails]
    return place_trails(places, ways, lines, set(starts))


def test_a_trail_goes_from_the_nearest_trail_to_the_place():
    (trail,) = made()
    assert trail["tags"] == {"name": "West Top"}
    assert place_id(trail) == 5
    assert [m["ref"] for m in trail["members"]] == [902]
    assert TrailLine.of(osm.osm_element_to_line(trail)).length == pytest.approx(
        860, abs=10
    )


def test_or_from_a_road():
    assert made(trails=(), starts=[SPUR[0]])
    assert not made(trails=())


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
