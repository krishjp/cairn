"""Merging entries of one trail, without losing anything that people did on them."""

from datetime import date

import pytest
from sqlalchemy import update
from sqlmodel import Session, select

from app.correct_trails import correct
from app.models.models import (
    Activity,
    Bookmark,
    CanonicalRoute,
    ClosureSuggestion,
    Comparison,
    HikeReview,
    OfficialTrail,
    ReviewPhoto,
    TrailCover,
    TrailNotice,
    User,
    UserRouteRating,
)
from app.services.corrections import find_duplicates, find_stubs, has_references

# North along a meridian, 0.01 degrees being 1.1 km
SUMMIT = [(-123.8, 48.0), (-123.8, 48.02), (-123.8, 48.05)]


def wkt(points):
    return "LINESTRING(" + ", ".join(f"{x} {y}" for x, y in points) + ")"


@pytest.fixture
def add(session: Session):
    def add(name, points=SUMMIT, osm_id=None, **fields):
        length = 111_200 * abs(points[-1][1] - points[0][1])
        route = CanonicalRoute(
            name=name,
            osm_id=osm_id,
            geometry=f"SRID=4326;{wkt(points)}",
            length_m=fields.pop("length_m", length),
            **fields,
        )
        session.add(route)
        session.flush()
        return route

    return add


@pytest.fixture
def storm_king(add):
    """The hiking route, and its paths under another spelling without the first bit."""
    keep = add("Mount Storm King Trail", osm_id=18016850)
    part = [(-123.8, 48.007), *SUMMIT[1:]]
    return keep, add("Mt. Storm King Trail", part, osm_id=-243355777)


@pytest.fixture
def people(session: Session):
    users = [User(display_name=n, username=f"corr_{n}") for n in ("ann", "ben", "cy")]
    session.add_all(users)
    session.flush()
    return users


def hike(session, user, route, score=None, comment=None):
    activity = Activity(
        user_id=user.id, raw_polyline=wkt(SUMMIT), canonical_route_id=route.id
    )
    session.add(activity)
    session.flush()
    if score is not None:
        session.add(
            HikeReview(activity_id=activity.id, score=score, public_comment=comment)
        )
        session.flush()
    return activity


def rate(session, user, route, score, **fields):
    session.add(
        UserRouteRating(
            user_id=user.id,
            canonical_route_id=route.id,
            rating_score=score,
            rating_mu=score,
            **fields,
        )
    )
    session.flush()


def hidden(session, route):
    session.refresh(route)
    return bool(route.is_inactive)


def test_a_dry_run_changes_nothing(session, storm_king, people):
    keep, drop = storm_king
    hike(session, people[0], drop)
    report = "\n".join(correct(session, dry_run=True))
    assert (
        "Mt. Storm King Trail" in report and "Merged into the same trail: 1" in report
    )
    assert not hidden(session, drop)
    assert has_references(drop.id, session) and not has_references(keep.id, session)


def test_everything_moves_to_the_trail_that_stays(session, storm_king, people):
    keep, drop = storm_king
    ann, ben, cy = people
    other = CanonicalRoute(
        name="Other", geometry="SRID=4326;LINESTRING(5 5, 5 5.01)", length_m=1100
    )
    session.add(other)
    session.flush()
    only_here = hike(session, ann, drop, 8.0, "Steep")
    rate(session, ann, drop, 8.0, public_comment="Steep", is_private=True)
    # Ben reviewed both entries, and once had to choose between them
    hike(session, ben, keep, 6.0)
    hike(session, ben, drop, 9.0)
    rate(session, ben, keep, 6.0)
    rate(session, ben, drop, 9.0, is_private=True)
    for winner, loser in ((drop, keep), (drop, other), (other, drop)):
        session.add(
            Comparison(
                user_id=ben.id, winner_route_id=winner.id, loser_route_id=loser.id
            )
        )
    for user, route in ((ann, drop), (ben, drop), (ben, keep)):
        session.add(Bookmark(user_id=user.id, canonical_route_id=route.id))
    photo = ReviewPhoto(activity_id=only_here.id, data=b"jpeg")
    session.add(photo)
    session.flush()
    session.add(TrailCover(canonical_route_id=drop.id, photo_id=photo.id))
    session.add(
        TrailNotice(
            route_id=drop.id,
            kind="caution",
            text="Ropes",
            source_url="https://example.org",
            checked_on=date(2026, 1, 1),
        )
    )
    drop.description = "To the top."
    session.flush()

    correct(session, dry_run=False)
    session.expire_all()

    assert hidden(session, drop) and not hidden(session, keep)
    assert not has_references(drop.id, session)
    hikes = session.exec(
        select(Activity).where(Activity.canonical_route_id == keep.id)
    ).all()
    assert len(hikes) == 3 and len(session.exec(select(HikeReview)).all()) == 3
    hers = session.get(UserRouteRating, (ann.id, keep.id))
    assert (hers.rating_score, hers.public_comment) == (8.0, "Steep")
    assert hers.is_private
    his = session.get(UserRouteRating, (ben.id, keep.id))
    assert his.rating_score == 7.5 and his.is_private
    chosen = session.exec(select(Comparison)).all()
    assert {(c.winner_route_id, c.loser_route_id) for c in chosen} == {
        (keep.id, other.id),
        (other.id, keep.id),
    }
    saved = session.exec(select(Bookmark)).all()
    assert {(b.user_id, b.canonical_route_id) for b in saved} == {
        (ann.id, keep.id),
        (ben.id, keep.id),
    }
    assert session.get(TrailCover, keep.id).photo_id == photo.id
    assert session.get(TrailCover, drop.id) is None
    assert session.exec(select(TrailNotice)).one().route_id == keep.id
    assert "Mt. Storm King Trail" in keep.aliases
    assert keep.description == "To the top."


def test_again_finds_nothing(session, storm_king, people):
    hike(session, people[0], storm_king[1])
    correct(session, dry_run=False)
    counts = [line for line in correct(session, dry_run=False) if line[:2] == "##"]
    assert counts and all(line.endswith(": 0") for line in counts)


def test_a_hike_of_a_small_piece_is_left_for_a_person(session, add, people):
    add("Howell Trail", osm_id=5)
    piece = add("Howell Trail", [(-123.8, 48.0), (-123.8, 48.01)], osm_id=90_000_000)
    hike(session, people[0], piece)
    report = "\n".join(correct(session, dry_run=False))
    assert "people hiked, rated or saved this part" in report
    assert not hidden(session, piece) and has_references(piece.id, session)


def test_sections_and_answers_of_admins_are_left_for_a_person(session, add, storm_king):
    keep, drop = storm_king
    add("Lower part", parent_id=drop.id, start_m=0.0, end_m=900.0)
    session.add(
        OfficialTrail(
            route_id=keep.id, name="x", source="y", line=[], length_m=1, status="used"
        )
    )
    session.flush()
    assert "it has sections" in "\n".join(correct(session, dry_run=False))
    assert not hidden(session, drop)


def test_what_isnt_sure_needs_to_be_asked_for(session, add):
    add("Ross Lake Trail", osm_id=-9)
    part = add("Ross Lake Trail", [(-123.8, 48.0), (-123.8, 48.02)], osm_id=-5)
    assert find_duplicates(session)[0].doubt
    correct(session, dry_run=False)
    assert not hidden(session, part)
    correct(session, dry_run=False, also={part.id}, skip={part.id})
    assert not hidden(session, part)
    correct(session, dry_run=False, also={part.id})
    assert hidden(session, part)


@pytest.mark.parametrize(
    "name,points",
    [
        ("Storm King Ridge", SUMMIT),
        ("Mount Storm King Trail #2", SUMMIT),
        ("Mount Storm King Trail", [(-123.7, 48.0), (-123.7, 48.05)]),
        ("Mount Storm King Trail via Marymere Falls", [(-123.8, 47.98), *SUMMIT]),
    ],
)
def test_other_trails_stay(session, add, name, points):
    add("Mount Storm King Trail #1", osm_id=1)
    osm_id = None if " via " in name else 2
    add(name, points, osm_id=osm_id)
    assert find_duplicates(session) == []


def test_short_single_paths_go_with_the_hikes_to_them(session, add, people):
    short = [(-123.8, 48.0), (-123.8, 48.001)]
    stub = add("Unnamed Trail 90000001", short, osm_id=90_000_001)
    to_it = [(-123.8, 47.98), *short]
    full = add("Unnamed Trail 90000001 via Creek", to_it)
    hiked = add("Spur", short, osm_id=90_000_002)
    hike(session, people[0], hiked)
    add("Long enough", osm_id=90_000_003)
    route = add("Short route", short, osm_id=4)
    gone = {entry.id for entry in find_stubs(session, [])}
    assert gone == {stub.id, full.id} and route.id not in gone


def test_shapes_told_by_the_older_rule(session, add):
    ring = [(0.0, 48.0), (0.03, 48.0), (0.03, 48.02), (0.0, 48.02), (0.0, 48.003)]
    loop = add("Franey Loop", ring, length_m=8500)
    session.exec(
        update(CanonicalRoute)
        .where(CanonicalRoute.id == loop.id)
        .values(shape="out_and_back")
    )
    assert "- 1: out_and_back to loop" in correct(session, dry_run=False)
    session.refresh(loop)
    assert loop.shape == "loop"


def test_a_full_hike_that_adds_nothing_goes_into_its_trail(session, add, people):
    trail = add("Kyhv Peak", osm_id=7)
    same = add("Kyhv Peak Trail via Rock Canyon", [(-123.8, 47.9995), *SUMMIT])
    from_road = add("Kyhv Peak Trail via Creek", [(-123.8, 47.995), *SUMMIT])
    hiked = hike(session, people[0], same)
    correct(session, dry_run=False)
    assert hidden(session, same) and not hidden(session, from_road)
    session.refresh(hiked)
    assert hiked.canonical_route_id == trail.id


def test_a_hiked_full_hike_of_a_piece_is_left_for_a_person(session, add, people):
    add("Hurricane Trail", osm_id=7)
    short = [(-123.8, 48.0), (-123.8, 48.01)]
    piece = add("Hurricane Trail", short, osm_id=90_000_001)
    full = add("Hurricane Trail via Creek", short)
    hike(session, people[0], full)
    correct(session, dry_run=False)
    assert hidden(session, piece) and not hidden(session, full)


def test_a_hiked_piece_goes_once_somebody_approves(session, add, people):
    trail = add("Howell Trail", osm_id=5)
    piece = add("Howell Trail", [(-123.8, 48.0), (-123.8, 48.01)], osm_id=90_000_000)
    hiked = hike(session, people[0], piece)
    correct(session, dry_run=False, also={piece.id})
    session.refresh(hiked)
    assert hidden(session, piece) and hiked.canonical_route_id == trail.id


def test_approved_ones_in_a_row_all_go_into_the_last(session, add, people):
    names = ["Ross Lake Trail"] * 3
    first, second, last = (
        add(name, [(-123.8, 48.0), (-123.8, 48.0 + 0.01 * size)], osm_id=-size)
        for size, name in enumerate(names, 1)
    )
    hiked = hike(session, people[0], first)
    correct(session, dry_run=False, also={first.id, second.id})
    session.refresh(hiked)
    assert hiked.canonical_route_id == last.id
    assert hidden(session, first) and hidden(session, second)


def test_two_numbers_are_never_merged_by_way_of_a_third(session, add):
    one = [(-123.8, 48.0), (-123.8, 48.045)]
    first = add("Peak Trail #1", one, osm_id=90_000_001)
    add("Peak Trail", [(-123.8, 48.0), (-123.8, 48.048)], osm_id=-90_000_002)
    add("Peak Trail #2", osm_id=3)
    correct(session, dry_run=False)
    assert not hidden(session, first)


def test_a_short_trail_that_gets_a_hike_stays(session, add, people):
    short, longer = (
        add("Spur", [(-123.8, 48.0), (-123.8, end)], osm_id=90_000_000 + n)
        for n, end in enumerate((48.0009, 48.001))
    )
    hike(session, people[0], short)
    correct(session, dry_run=False)
    assert hidden(session, short) and not hidden(session, longer)


def test_a_closure_still_knows_its_notice(session, storm_king):
    keep, drop = storm_king
    notice = TrailNotice(
        route_id=drop.id,
        kind="closure",
        text="Closed",
        source_url="https://example.org",
        checked_on=date(2026, 1, 1),
    )
    session.add(notice)
    session.flush()
    session.add(
        ClosureSuggestion(
            source="Park",
            route_id=drop.id,
            names="Storm King",
            words="Closed",
            parts=[[0, 10]],
            kind="closure",
            text="Closed",
            source_url="https://example.org",
            seen_on=date(2026, 1, 1),
            status="published",
            notice_id=notice.id,
        )
    )
    session.flush()
    correct(session, dry_run=False)
    moved = session.exec(select(ClosureSuggestion)).one()
    assert (moved.route_id, moved.notice_id) == (keep.id, notice.id)
    assert moved.parts == [[0.0, 1e9]]  # Shown on every section until it is known


def test_two_numbers_never_go_into_one_trail(session, add):
    add("Peak Trail", osm_id=3)
    numbered = [
        add(f"Peak Trail #{n}", [(-123.8, 48.0), (-123.8, end)], osm_id=90_000_000 + n)
        for n, end in ((1, 48.045), (2, 48.048))
    ]
    correct(session, dry_run=False)
    assert not any(hidden(session, route) for route in numbered)
    correct(session, dry_run=False, also={numbered[0].id})
    correct(session, dry_run=False)  # Still knows that #1 went there
    assert [hidden(session, route) for route in numbered] == [True, False]


def test_a_full_hike_of_a_longer_trail_is_not_one_to_its_last_path(session, add):
    add("Peak Trail", [(-123.8, 48.0), (-123.8, 48.01)], osm_id=3)
    last = [(-123.8, 48.009), (-123.8, 48.01)]
    path = add("Peak Trail", last, osm_id=90_000_001)
    whole = [(-123.8, 47.995), (-123.8, 48.0), *last]
    full = add("Peak Trail via Road", whole)
    correct(session, dry_run=False)
    assert hidden(session, path) and not hidden(session, full)


def test_a_full_hike_of_another_number_is_not_one_to_a_short_path(session, add):
    last = [(-123.8, 48.009), (-123.8, 48.01)]
    stub = add("Peak Trail #1", last, osm_id=90_000_001)
    full = add("Peak Trail #2 via Road", [(-123.8, 47.995), *last])
    assert [entry.id for entry in find_stubs(session, [])] == [stub.id]
    assert not hidden(session, full)
