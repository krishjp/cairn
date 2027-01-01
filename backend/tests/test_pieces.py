"""Putting pieces of one trail together that were saved as trails of their own."""

import pytest
from geoalchemy2.shape import to_shape
from sqlmodel import select
from test_corrections import add, hike, people  # noqa: F401

from app.correct_trails import correct
from app.models.models import Activity, TrailApproach, TrailPoint, TrailSearch
from app.services.pieces import find_pieces


def north(start, end):
    return [(-123.8, start), (-123.8, end)]


@pytest.fixture
def stewart(add):  # noqa: F811
    keep = add("Stewart Trail", north(48.0, 48.02), -50, sac_scale={"hiking": 2000.0})
    drop = add("Stewart", north(48.02, 48.026), -40, sac_scale={"hiking": 600.0})
    return keep, drop


def test_a_piece_goes_on_from_its_trail(session, stewart):
    keep, drop = stewart
    for route, name, at in ((keep, "Lake", 100.0), (drop, "Peak", 600.0)):
        point = TrailPoint(route_id=route.id, name=name, kind="peak", distance_m=at)
        session.add(point)
    session.flush()
    correct(session, dry_run=True)
    assert keep.length_m < 2300 and not drop.is_inactive
    correct(session, dry_run=False)
    session.refresh(keep)
    session.refresh(drop)
    line = to_shape(keep.geometry)
    assert (line.coords[0], line.coords[-1]) == ((-123.8, 48.0), (-123.8, 48.026))
    assert keep.length_m == pytest.approx(2891, abs=5)
    assert drop.is_inactive and "Stewart" in keep.aliases.split("\n")
    assert keep.sac_scale == {"hiking": 2600.0}
    # The next import knows it by its lowest path
    assert (keep.osm_id, drop.osm_id) == (-40, -50)
    points = session.exec(
        select(TrailPoint)
        .where(TrailPoint.route_id == keep.id)
        .order_by(TrailPoint.distance_m)
    ).all()
    assert [point.name for point in points] == ["Lake", "Peak"]
    assert points[1].distance_m == pytest.approx(2824, abs=10)
    assert find_pieces(session) == []


def test_several_pieces_make_one_line(session, stewart, add):  # noqa: F811
    keep, _ = stewart
    add("The Stewart Trail", north(47.99, 48.0), -60)
    correct(session, dry_run=False)
    session.refresh(keep)
    line = to_shape(keep.geometry)
    assert (line.coords[0][1], line.coords[-1][1]) == (47.99, 48.026)


def test_pieces_that_people_hiked_are_for_a_person(session, stewart, people):  # noqa: F811
    keep, drop = stewart
    activity = hike(session, people[0], drop)
    (piece,) = find_pieces(session)
    assert "hiked" in piece.doubt
    correct(session, dry_run=False)
    assert not drop.is_inactive
    correct(session, dry_run=False, also={drop.id})
    session.refresh(drop)
    assert drop.is_inactive
    assert session.get(Activity, activity.id).canonical_route_id == keep.id


def test_a_short_piece_across_a_gap_is_only_hidden(session, add):  # noqa: F811
    keep = add("Rim Trail", north(48.0, 48.02), -50)
    short = add("Rim Trail", north(48.022, 48.027), -40)
    far = add("Rim Trail", north(48.03, 48.035), -41)
    long = add("Rim Trail", north(47.985, 47.998), -42)
    before = keep.length_m
    correct(session, dry_run=False)
    for route in (keep, short, far, long):
        session.refresh(route)
    assert short.is_inactive and keep.length_m == before and keep.osm_id == -50
    assert not far.is_inactive and not long.is_inactive


def test_mapped_routes_and_other_numbers_stay(session, add):  # noqa: F811
    add("Peak Trail", north(48.0, 48.02), 3)
    add("Peak", north(48.02, 48.03), 4)
    add("Lake Trail #1", north(49.0, 49.02), -50)
    add("Lake Trail #2", north(49.02, 49.025), -40)
    assert find_pieces(session) == []


def test_full_hikes_go_on_to_the_new_end(session, stewart, add):  # noqa: F811
    def full_hike(way, line, trail):
        route = add(f"{trail} via Road", line)
        ways = [{"line": way, "via": "Road"}]
        joined = TrailApproach(
            route_id=route.id, status="joined", ways=ways, missing_share=0
        )
        session.add(joined)
        session.flush()
        return route

    there = north(47.99, 48.0)
    ours = full_hike(there, [there[0], *north(48.0, 48.02)], "Stewart Trail")
    # To the place where the two met, which is halfway now
    side = [(-123.81, 48.02), (-123.8, 48.02)]
    other = full_hike(side, [side[0], *north(48.02, 48.026)], "Stewart")
    # From the same place to the piece, so the same walk as ours now
    along = north(47.99, 48.02)
    again = full_hike(along, [*along, (-123.8, 48.026)], "Stewart")
    correct(session, dry_run=False)
    for route in (ours, other, again):
        session.refresh(route)
    line = to_shape(ours.geometry)
    assert (line.coords[0][1], line.coords[-1][1]) == (47.99, 48.026)
    assert other.is_inactive and not ours.is_inactive
    assert again.is_inactive


def test_a_short_piece_goes_to_the_trail_that_stays(session, add, people):  # noqa: F811
    keep = add("Rim Trail", north(48.0, 48.02), -50)
    middle = add("Rim Trail", north(48.02, 48.03), -51)
    short = add("Rim Trail", north(48.032, 48.037), -52)
    activity = hike(session, people[0], short)
    correct(session, dry_run=False, also={short.id})
    session.refresh(middle)
    session.refresh(short)
    assert middle.is_inactive and short.is_inactive
    assert session.get(Activity, activity.id).canonical_route_id == keep.id


def test_numbers_it_is_known_by_count(session, add):  # noqa: F811
    add("Peak Trail #1", north(48.0, 48.02), -50)
    add("Peak Trail", north(48.02, 48.03), -51, aliases="Peak Trail #2")
    assert find_pieces(session) == []


def test_places_of_one_name_far_apart_both_stay(session, stewart):
    for route, at in zip(stewart, (100.0, 600.0)):
        point = dict(name="Fire Road", kind="junction", distance_m=at)
        session.add(TrailPoint(route_id=route.id, **point))
    session.flush()
    correct(session, dry_run=False)
    of_keep = select(TrailPoint).where(TrailPoint.route_id == stewart[0].id)
    assert len(session.exec(of_keep).all()) == 2


def test_a_run_that_stops_leaves_whole_trails(session, stewart, add, monkeypatch):  # noqa: F811
    from app import correct_trails

    add("The Stewart Trail", north(47.99, 48.0), -60)
    done, commits = [], []
    real = correct_trails.join
    monkeypatch.setattr(correct_trails, "join", lambda *a: (real(*a), done.append(1)))
    commit = session.commit
    monkeypatch.setattr(
        session, "commit", lambda: (commits.append(len(done)), commit())
    )
    correct(session, dry_run=False)
    assert len(done) == 2 and 1 not in commits


def test_a_piece_in_doubt_brings_no_other_nearer(session, add, people):  # noqa: F811
    add("Rim Trail", north(48.0, 48.02), -50)
    middle = add("Rim Trail", north(48.02, 48.024), -51)
    short = add("Rim Trail", north(48.026, 48.0305), -52)
    hike(session, people[0], middle)
    correct(session, dry_run=False)
    session.refresh(short)
    assert not short.is_inactive


def test_searches_find_the_whole_trail_by_places_of_its_pieces(
    client,
    session,
    stewart,
    add,  # noqa: F811
):
    def found(place):
        res = client.get("/api/v1/routes/search", params={"q": place}).json()
        return [(r["id"], r["matched_place"]) for r in res]

    keep, drop = stewart
    # Too far to be joined, so it is only hidden
    short = add("Stewart", north(48.0275, 48.03), -30)
    points = [
        TrailPoint(route_id=route.id, name=name, kind=kind, distance_m=at)
        for route, name, kind, at in (
            (keep, "Zebra Lookout", "viewpoint", 100.0),
            (keep, "Gnu Falls", "waterfall", 2200.0),
            (drop, "Gnu Falls", "waterfall", 50.0),
            (drop, "Yak Junction", "junction", 300.0),
            (drop, "Okapi Peak", "peak", 600.0),
            (short, "Ibex Pass", "pass", 100.0),
        )
    ]
    session.add_all(points)
    session.flush()
    peak_id = points[4].id
    assert found("okapi peak") == [(drop.id, "Okapi Peak")]
    assert found("ibex pass") == [(short.id, "Ibex Pass")]
    correct(session, dry_run=False)
    for route in (keep, drop, short):
        session.refresh(route)
    assert drop.is_inactive and short.is_inactive and not keep.is_inactive
    # The same row, which has another trail now
    session.expire_all()
    assert session.get(TrailPoint, peak_id).route_id == keep.id
    for place in ("Zebra Lookout", "Gnu Falls", "Okapi Peak"):
        assert found(place) == [(keep.id, place)]
    assert found("yak junction") == found("ibex pass") == []
    (kept,) = session.exec(select(TrailSearch)).all()
    assert kept.route_id == keep.id
    passed = [" zebra lookout ", " gnu falls ", " okapi peak "]
    assert kept.points.split("\n") == ["", *passed, ""]
