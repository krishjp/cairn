"""Trail import, matching and sections, on real trails from the sample file."""

import copy
import json
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

import numpy as np
import pytest
from geoalchemy2.shape import from_shape, to_shape
from shapely.geometry import LineString
from sqlmodel import Session, delete, select

from tests.conftest import add_hike
from app.core.config import settings
from app.core.db import engine
from app.models.models import (
    Activity,
    CanonicalRoute,
    SectionSuggestion,
    TrailPoint,
    User,
    UserRouteRating,
    start_of,
)
from app.services import osm, strava, strava_mock
from app.services.matching import (
    describe_suggestion,
    find_match,
    match_activity_to_route,
)
from app.services.osm import import_trails, with_named_trails
from app.services.sections import get_or_create_section, line_facts
from app.services.trail_line import TrailLine

SAMPLE = json.loads(osm.SAMPLE_FILE.read_text())
API = "/api/v1"


def element(name):
    return copy.deepcopy(
        next(e for e in SAMPLE["elements"] if e["tags"]["name"] == name)
    )


@pytest.fixture
def add(session):
    def add(name, with_points=True):
        context = SAMPLE["context"] if with_points else []
        return osm.import_trail(element(name), context, session)

    return add


@pytest.fixture
def jmt(add):
    return add("John Muir Trail")


@pytest.fixture
def short_half_dome(add, monkeypatch):
    """As OpenStreetMap names it: a short trail that starts on the John Muir Trail."""
    monkeypatch.setattr(osm, "APPROACHES", {})
    return add("Half Dome Trail")


@pytest.fixture
def me(session):
    user = User(display_name="Hiker", username="section_hiker")
    session.add(user)
    session.flush()
    return user


def walk(line: LineString, noise_m=5.0, seed=0) -> np.ndarray:
    """A GPS-like track along a line: a fix every 10 m, with drifting error."""
    trail = TrailLine.of(line)
    at = np.arange(0, trail.length, 10)
    fixes = np.stack([np.interp(at, trail.at, axis) for axis in trail.points.T], axis=1)
    drift = np.random.default_rng(seed).normal(0, noise_m, (len(fixes) // 5 + 1, 2))
    return fixes + np.repeat(drift, 5, axis=0)[: len(fixes)] / [88_000, 111_320]


def part(route, start_m, end_m) -> LineString:
    return TrailLine.of(route.geometry).slice(start_m, end_m)


def match(track, session):
    return find_match(TrailLine(track), session)


def gpx(track) -> dict:
    points = "".join(f'<trkpt lat="{lat}" lon="{lon}"/>' for lon, lat in track)
    body = (
        '<gpx xmlns="http://www.topografix.com/GPX/1/1" version="1.1" creator="t">'
        f"<trk><trkseg>{points}</trkseg></trk></gpx>"
    )
    return {"file": ("hike.gpx", body.encode())}


# --- Matching ---


@pytest.mark.parametrize("start,length", [(2000, 500), (0, 12_000), (20_000, 90_000)])
def test_part_of_a_trail_is_suggested_not_matched(session, jmt, start, length):
    matched, (trail, fit) = match(walk(part(jmt, start, start + length)), session)
    assert matched is None
    assert trail.id == jmt.id
    assert (fit.start_m, fit.end_m) == pytest.approx((start, start + length), abs=60)


def test_whole_trail_matches_in_either_direction(session, add):
    mist = add("Mist Trail")
    track = walk(to_shape(mist.geometry))
    for t in (track, track[::-1], np.vstack([track, track[::-1]])):
        (route, score), partial = match(t, session)
        assert route.id == mist.id and score > 0.95 and partial is None


def test_out_and_back_on_the_same_points(session, jmt):
    out = np.array(part(jmt, 40_000, 45_000).coords)
    _, (trail, fit) = match(np.vstack([out, out[::-1]]), session)
    assert fit.on_trail > 0.99
    assert (fit.start_m, fit.end_m) == pytest.approx((40_000, 45_000), abs=30)


def test_hike_over_two_trails_has_no_suggestion(session, jmt, short_half_dome):
    half_dome = to_shape(short_half_dome.geometry)
    fork, away = TrailLine.of(jmt.geometry).locate(*half_dome.coords[0])
    assert away < 5
    track = np.vstack([walk(part(jmt, 0, fork)), walk(half_dome)])
    assert match(track, session) == (None, None)


def test_section_is_matched_before_its_trail(session, jmt):
    section, _ = get_or_create_section(jmt.id, 0, 5722, None, session)
    (route, _), _ = match(walk(part(jmt, 100, 5650)), session)
    assert route.id == section.id


def test_loop(session, add):
    loop = add("Yosemite Valley Loop Trail")
    length = loop.length_m
    whole = np.vstack([walk(part(loop, 9000, length)), walk(part(loop, 0, 9000))])
    assert match(whole, session)[0][0].id == loop.id
    _, (_, fit) = match(walk(part(loop, 0, 3000)), session)
    assert (fit.start_m, fit.end_m) == pytest.approx((0, 3000), abs=60)
    # Past the point where the line starts: no section can describe it
    seam = np.vstack(
        [walk(part(loop, length - 3000, length)), walk(part(loop, 0, 3000))]
    )
    assert match(seam, session) == (None, None)


def test_buffer_is_in_real_metres(session):
    trail = LineString([(-119.5, 37.7), (-119.5, 37.75)])
    route = CanonicalRoute(name="North", geometry=from_shape(trail, srid=4326))
    session.add(route)
    session.flush()

    def shifted(metres):
        return np.array(trail.coords) + [metres / 88_200, 0]

    assert match(shifted(18), session)[0][0].id == route.id
    assert match(shifted(22), session) == (None, None)


# --- Import ---


def test_points_are_in_order_with_kinds(session, jmt):
    points = session.exec(
        select(TrailPoint)
        .where(TrailPoint.route_id == jmt.id)
        .order_by(TrailPoint.distance_m)
    ).all()
    by_name = {p.name: p for p in points}
    assert points[0].name == "Happy Isles Trailhead"
    assert by_name["Donohue Pass"].kind == "pass"
    assert by_name["Donohue Pass"].distance_m == pytest.approx(56_550, abs=100)
    assert by_name["Rush Creek Trail junction"].kind == "junction"
    assert "John Muir Trail junction" not in by_name


def test_line_for_the_map(client, me, add):
    for name in ("John Muir Trail", "Mist Trail"):
        trail = add(name)
        full = TrailLine.of(trail.geometry)
        body = client.get(f"{API}/routes/{trail.id}/sections").json()
        line = body["line"]
        assert 2 < len(line) <= 1500
        assert len(json.dumps(line)) < 50_000
        distances = [at for _, _, at in line]
        assert distances == sorted(distances)
        assert distances[0] == 0
        assert distances[-1] == pytest.approx(full.length, abs=0.1)
        # Each point is where the full trail is at that distance
        for lon, lat, at in line[:: len(line) // 20]:
            away = TrailLine([(lon, lat), full.point_at(at)]).length
            assert away < 2
        # And the full trail never strays far from the simplified line
        simple = TrailLine([(lon, lat) for lon, lat, _ in line])
        assert max(simple.locate(*p)[1] for p in full.points[::20]) < 32


def test_viewpoints_are_imported_and_name_sections(client, session, me, jmt):
    body = client.get(f"{API}/routes/{jmt.id}/sections").json()
    kinds = {p["name"]: (p["kind"], p["distance_m"]) for p in body["points"]}
    kind, at = kinds["Clark Point"]
    assert kind == "viewpoint"
    assert at == pytest.approx(3817, abs=20)
    section = create(client, jmt.id, at, 5722).json()["section"]
    assert section["name"] == "Clark Point to Nevada Fall"


def test_viewpoint_reach_and_kind(session):
    trail = {
        "type": "way",
        "id": 1,
        "geometry": [{"lon": -119.5, "lat": 37.7}, {"lon": -119.5, "lat": 37.8}],
    }

    def place(name, metres_away, **tags):
        lon = -119.5 + metres_away / 88_000
        tags = {"name": name, "tourism": "viewpoint", **tags}
        return {"type": "node", "id": 2, "lon": lon, "lat": 37.75, "tags": tags}

    context = [
        place("Near", 90),
        place("Far", 120),
        place("Summit", 0, natural="peak"),  # What it is says more than its view
    ]
    points = osm.find_points(trail, osm.osm_element_to_line(trail), [], context)
    assert {p.name: p.kind for p in points} == {"Near": "viewpoint", "Summit": "peak"}


def test_reseeding_repairs_a_broken_trail(session, me):
    broken = CanonicalRoute(
        osm_id=1244828, name="Old", geometry="LINESTRING(-119 37, -118 36, -119 37)"
    )
    session.add(broken)
    session.flush()
    session.add(UserRouteRating(user_id=me.id, canonical_route_id=broken.id))
    session.flush()
    old_id = broken.id

    osm.import_trails([element("John Muir Trail")], SAMPLE["context"], session)

    route = session.exec(
        select(CanonicalRoute).where(CanonicalRoute.osm_id == 1244828)
    ).one()
    assert route.id == old_id and route.name == "John Muir Trail"
    assert route.length_m == pytest.approx(333_300, abs=500)
    assert session.get(UserRouteRating, (me.id, old_id))


def test_reseeding_keeps_sections_in_place(session, jmt):
    section, _ = get_or_create_section(jmt.id, 56_553, 64_670, None, session)
    before = to_shape(section.geometry)
    changed = element("John Muir Trail")
    # Reversed, and without its first few ways, so every position is different
    changed["members"] = changed["members"][:4:-1]

    osm.import_trails([changed], None, session)

    session.refresh(section)
    session.refresh(jmt)
    assert jmt.length_m < 333_000
    after = to_shape(section.geometry)
    assert section.length_m == pytest.approx(before_length(before), abs=20)
    assert before.hausdorff_distance(after) < 0.0005
    assert part(jmt, section.start_m, section.end_m).equals_exact(after, 1e-6)


def before_length(line):
    return TrailLine.of(line).length


def test_reseeding_never_strands_a_section(session, jmt):
    get_or_create_section(jmt.id, 0, 5722, None, session)
    changed = element("John Muir Trail")
    changed["members"] = changed["members"][40:]  # The section's part is gone
    length = jmt.length_m
    osm.import_trails([changed], SAMPLE["context"], session)
    session.refresh(jmt)
    assert jmt.length_m == length


def test_failed_context_keeps_the_points(session, jmt):
    osm.import_trails([element("John Muir Trail")], None, session)
    assert len(session.exec(select(TrailPoint.id)).all()) > 50


# --- API ---


def test_search(client, session, me, jmt):
    get_or_create_section(jmt.id, 56_553, 64_670, "John Muir Trail high point", session)
    by_alias = client.get(f"{API}/routes/search", params={"q": "jmt"}).json()
    assert [r["name"] for r in by_alias] == ["John Muir Trail"]
    assert by_alias[0]["section_count"] == 1 and by_alias[0]["parent"] is None
    trail, section = client.get(
        f"{API}/routes/search", params={"q": "john muir"}
    ).json()
    assert trail["id"] == jmt.id
    assert section["parent"] == {"id": jmt.id, "name": "John Muir Trail"}
    assert section["length_m"] == pytest.approx(8117)
    assert client.get(f"{API}/routes/search", params={"q": "100%"}).json() == []


def create(client, route_id, start_m, end_m, name=None):
    return client.post(
        f"{API}/routes/{route_id}/sections",
        json={"start_m": start_m, "end_m": end_m, "name": name},
    )


def test_create_section_and_names(client, me, jmt):
    res = create(client, jmt.id, 64_600, 56_600).json()
    assert res["created"] is True
    assert res["section"]["name"] == "Donohue Pass to Island Pass"
    assert res["section"]["start_m"] < res["section"]["end_m"]

    near = create(client, jmt.id, 56_400, 64_800, "Another name").json()
    assert near["created"] is False
    assert near["section"]["id"] == res["section"]["id"]

    different = create(client, jmt.id, 56_100, 64_670, "  High passes ").json()
    assert different["created"] is True
    assert different["section"]["name"] == "High passes"


def test_short_sections_need_closer_ends(client, me, jmt):
    first = create(client, jmt.id, 41_000, 41_600).json()
    assert create(client, jmt.id, 41_050, 41_650).json()["created"] is False
    second = create(client, jmt.id, 41_200, 41_800).json()
    assert second["created"] and second["section"]["id"] != first["section"]["id"]


def test_section_without_points_is_named_by_miles(client, me, add):
    mist = add("Mist Trail", with_points=False)
    section = create(client, mist.id, 805, 2414).json()["section"]
    assert section["name"] == "Mist Trail, mile 0.5 to 1.5"


@pytest.mark.parametrize(
    "start,end,message",
    [
        (0, 300, "at least 0.25 miles (400 metres)"),
        (-50, 5000, "past the end"),
        (0, 900_000, "past the end"),
        (500, 332_500, "Log the whole trail"),
    ],
)
def test_bad_sections(client, me, jmt, start, end, message):
    res = create(client, jmt.id, start, end)
    assert res.status_code == 400
    assert message in res.json()["detail"]


def test_no_section_of_a_section(client, me, jmt):
    section = create(client, jmt.id, 0, 5722).json()["section"]
    assert create(client, section["id"], 0, 2000).status_code == 400
    assert create(client, -1, 0, 2000).status_code == 404


def test_sections_are_best_rated_first(client, session, me, jmt):
    ids = [
        create(client, jmt.id, s, s + 5000).json()["section"]["id"] for s in (0, 9000)
    ]
    friend = User(display_name="Other", username="section_other")
    session.add(friend)
    session.flush()
    session.add(
        UserRouteRating(user_id=friend.id, canonical_route_id=ids[1], rating_score=9)
    )
    add_hike(session, friend.id, ids[1])

    body = client.get(f"{API}/routes/{jmt.id}/sections").json()
    assert body["trail"]["length_m"] == jmt.length_m
    assert body["points"][0]["kind"] == "trailhead"
    assert [(s["id"], s["rating"], s["rating_count"]) for s in body["sections"]] == [
        (ids[1], 9, 1),
        (ids[0], None, 0),
    ]


def test_route_detail(client, me, jmt):
    section = create(client, jmt.id, 0, 5722).json()["section"]
    trail = client.get(f"{API}/ranking/route/{jmt.id}").json()
    assert (trail["parent"], trail["start_m"], trail["section_count"]) == (
        None,
        None,
        1,
    )
    detail = client.get(f"{API}/ranking/route/{section['id']}").json()
    assert detail["parent"] == {"id": jmt.id, "name": "John Muir Trail"}
    assert (detail["start_m"], detail["end_m"], detail["length_m"]) == (0, 5722, 5722)


def test_lengths_say_whether_they_are_one_way(client, session, me, add, jmt):
    """Wherever a trail's length is shown, not only on its own page and in search."""
    mist = add("Mist Trail")
    section = create(client, jmt.id, 0, 5000).json()["section"]
    assert section["is_one_way"]
    body = client.get(f"{API}/routes/{jmt.id}/sections").json()
    assert body["trail"]["is_one_way"]
    assert [s["is_one_way"] for s in body["sections"]] == [True]

    add_hike(session, me.id, section["id"])
    add_hike(session, me.id, mist.id)
    session.add(UserRouteRating(user_id=me.id, canonical_route_id=mist.id))
    pair = client.get(
        f"{API}/ranking/next-pair", params={"fixed_route_id": section["id"]}
    ).json()
    cards = pair["route_a"], pair["route_b"]
    assert [(c["is_one_way"], c["length_m"] > 0) for c in cards] == [(True, True)] * 2
    assert cards[0]["parent"] == {"id": jmt.id, "name": jmt.name}
    assert cards[1]["parent"] is None


def test_upload_suggest_and_accept(client, session, me, jmt):
    track = walk(part(jmt, 56_553, 64_670))
    res = client.post(f"{API}/activities/gpx", files=gpx(track)).json()
    assert res["route_id"] is None
    suggestion = res["suggestion"]
    assert suggestion["trail"]["id"] == jmt.id
    assert suggestion["name"] == "Donohue Pass to Island Pass"
    assert suggestion["existing_section"] is None

    board = client.get(f"{API}/ranking/personal-leaderboard").json()
    assert [a["suggestion"] for a in board["unmatched_activities"]] == [suggestion]

    url = f"{API}/activities/{res['activity']['id']}/section"
    accepted = client.post(url).json()
    assert accepted["created"] is True
    assert accepted["activity"]["canonical_route_id"] == accepted["route_id"]
    again = client.post(url).json()
    assert (again["route_id"], again["created"]) == (accepted["route_id"], False)
    elsewhere = client.post(url, json={"start_m": 60_000, "end_m": 64_000})
    assert elsewhere.status_code == 409

    # Someone else's hike on the same part now matches the section by itself
    later = client.post(
        f"{API}/activities/gpx", files=gpx(walk(part(jmt, 56_600, 64_600), seed=2))
    )
    assert later.json()["route_id"] == accepted["route_id"]
    assert later.json()["suggestion"] is None


def test_accept_with_changes(client, me, jmt):
    res = client.post(
        f"{API}/activities/gpx", files=gpx(walk(part(jmt, 40_000, 45_000)))
    ).json()
    url = f"{API}/activities/{res['activity']['id']}/section"
    assert client.post(url, json={"end_m": 40_100}).status_code == 400
    accepted = client.post(url, json={"end_m": 46_039, "name": "Lyell"}).json()
    section = client.get(f"{API}/ranking/route/{accepted['route_id']}").json()
    assert (section["name"], section["end_m"]) == ("Lyell", 46_039)


def test_suggestion_offers_a_section_made_later(client, session, me, jmt):
    client.post(f"{API}/activities/gpx", files=gpx(walk(part(jmt, 40_000, 45_000))))
    section, _ = get_or_create_section(jmt.id, 40_000, 45_000, "Meadow", session)
    session.commit()
    board = client.get(f"{API}/ranking/personal-leaderboard").json()
    assert board["unmatched_activities"][0]["suggestion"]["existing_section"] == {
        "id": section.id,
        "name": "Meadow",
    }


def test_accept_needs_your_own_hike_with_a_suggestion(client, session, me, jmt):
    other = User(display_name="Other", username="section_other")
    session.add(other)
    session.flush()
    track = from_shape(part(jmt, 40_000, 45_000), srid=4326)
    theirs = Activity(user_id=other.id, raw_polyline=track)
    off_map = Activity(user_id=me.id, raw_polyline="SRID=4326;LINESTRING(0 0, 0.1 0.1)")
    session.add_all([theirs, off_map])
    session.flush()
    assert client.post(f"{API}/activities/{theirs.id}/section").status_code == 404
    assert client.post(f"{API}/activities/{uuid.uuid4()}/section").status_code == 404
    assert client.post(f"{API}/activities/{off_map.id}/section").status_code == 400


def test_old_unmatched_hikes_get_a_suggestion(client, session, me, jmt):
    track = from_shape(part(jmt, 40_000, 45_000), srid=4326)
    session.add(Activity(user_id=me.id, raw_polyline=track))
    session.flush()
    for _ in range(2):
        board = client.get(f"{API}/ranking/personal-leaderboard").json()
        suggestion = board["unmatched_activities"][0]["suggestion"]
        assert suggestion["trail"]["id"] == jmt.id
    assert len(session.exec(select(SectionSuggestion)).all()) == 1


def test_mock_strava_has_a_partial_hike(session, me, jmt, monkeypatch):
    monkeypatch.setattr(settings, "STRAVA_MOCK", True)
    monkeypatch.setattr(strava_mock, "engine", session.connection())
    hikes = strava.get_recent_activities("t")
    partial = next(h for h in hikes if h["name"].startswith("Part of"))
    assert partial["id"] < 2**53
    assert strava.get_activity(partial["id"], "t")["name"] == partial["name"]
    activity = Activity(
        user_id=me.id,
        raw_polyline=from_shape(
            strava.read_stream(strava.get_activity_stream(partial["id"], "t")).line,
            srid=4326,
        ),
    )
    session.add(activity)
    session.flush()
    assert match_activity_to_route(activity.id, session=session) is None
    assert session.get(SectionSuggestion, activity.id).route_id == jmt.id


def test_two_people_creating_the_same_section_at_once():
    """Needs real commits, so it cleans up after itself."""
    line = LineString([(-140.0, 10.0), (-140.0, 10.1)])
    with Session(engine) as session:
        trail = CanonicalRoute(name="Race", geometry=from_shape(line, srid=4326))
        session.add(trail)
        session.commit()
        trail_id = trail.id

    def make(offset):
        with Session(engine) as session:
            section, created = get_or_create_section(
                trail_id, 1000 + offset, 5000 + offset, None, session
            )
            session.commit()
            return section.id, created

    try:
        with ThreadPoolExecutor(8) as pool:
            results = list(pool.map(make, range(0, 80, 10)))
        assert len({section_id for section_id, _ in results}) == 1
        assert sum(created for _, created in results) == 1
    finally:
        with Session(engine) as session:
            session.exec(
                delete(CanonicalRoute).where(CanonicalRoute.parent_id == trail_id)
            )
            session.exec(delete(CanonicalRoute).where(CanonicalRoute.id == trail_id))
            session.commit()


def test_existing_section_is_suggested_for_an_unchecked_hike(session, jmt, me):
    """As after trails are imported again: the section is there, the hike unassigned."""
    section, _ = get_or_create_section(jmt.id, 20_000, 30_000, None, session)
    hike = add_hike(
        session,
        me.id,
        None,
        raw_polyline=from_shape(LineString(walk(part(jmt, 20_000, 30_000))), 4326),
    )

    suggestion = describe_suggestion(hike, session)

    assert suggestion["trail"]["id"] == jmt.id
    assert suggestion["existing_section"]["id"] == section.id
    assert hike.canonical_route_id is None  # Its owner still has to say so


def lollipop(trail, extra_m) -> LineString:
    """All of a trail, then somewhere else."""
    line = list(to_shape(trail.geometry).coords)
    lon, lat = line[-1]
    return LineString([*line, (lon + extra_m / 88_000, lat)])


def test_whole_trail_with_another_way_back_is_offered(
    client, session, me, short_half_dome
):
    trail = short_half_dome
    track = walk(lollipop(trail, 2000))

    suggestion = client.post(f"{API}/activities/gpx", files=gpx(track)).json()
    hike_id, route_id = suggestion["activity"]["id"], suggestion["route_id"]
    suggestion = suggestion["suggestion"]

    assert route_id is None  # Offered, not decided for them
    assert suggestion["trail"]["id"] == trail.id
    assert suggestion["name"] == "Half Dome Trail"
    assert suggestion["is_whole"] is True and suggestion["existing_section"] is None

    for _ in range(2):  # Accepted twice
        accepted = client.post(f"{API}/activities/{hike_id}/section")
        assert accepted.status_code == 200
        assert accepted.json()["route_id"] == trail.id


def test_whole_trail_that_is_a_small_part_of_the_hike_is_not_offered(
    session, short_half_dome
):
    trail = short_half_dome
    track = walk(lollipop(trail, 6000))
    assert match(track, session) == (None, None)


def test_unchecked_hike_on_a_whole_trail_is_offered_it(session, me, short_half_dome):
    trail = short_half_dome
    line = from_shape(LineString(walk(to_shape(trail.geometry))), 4326)
    hike = add_hike(session, me.id, None, raw_polyline=line)

    suggestion = describe_suggestion(hike, session)

    assert suggestion["is_whole"] is True and suggestion["trail"]["id"] == trail.id
    assert hike.canonical_route_id is None


def _reload(session, model):
    session.expire_all()
    return session.exec(select(model)).all()


def test_named_paths_are_imported_once_and_updated(session):
    def way(id, *lats):
        points = [{"lat": lat, "lon": 6.0} for lat in lats]
        tags = {"name": "Boat Trail"}
        return {"type": "way", "id": id, "tags": tags, "geometry": points}

    bbox = "50,5,51,7"
    first = with_named_trails([], [way(8, 50.1, 50.11), way(9, 50.11, 50.12)], bbox)
    import_trails(first, [], session)
    # Someone mapped more of it since, with a lower id
    more = [way(3, 50.09, 50.1), way(8, 50.1, 50.11), way(9, 50.11, 50.12)]
    import_trails(with_named_trails([], more, bbox), [], session)

    (trail,) = _reload(session, CanonicalRoute)
    assert trail.name == "Boat Trail"
    assert trail.length_m == pytest.approx(3337, abs=5)
    assert with_named_trails([], [way(8, 40.1, 40.2)], bbox) == []  # Outside the area


@pytest.fixture
def three_trails(session, me):
    """A hike of 2.2 km on Boat, 3.3 of the 5.6 km of Ridge, and 1.1 km elsewhere."""

    def add_trail(name, *points):
        line = from_shape(LineString(points), 4326)
        length_m = TrailLine.of(line).length
        route = CanonicalRoute(name=name, geometry=line, length_m=length_m)
        session.add(route)
        session.flush()
        return route

    boat = add_trail("Boat", (6, 50), (6, 50.02))
    ridge = add_trail("Ridge", (6, 50.02), (6, 50.07))
    crossing = add_trail("Crossing", (5.9, 50.01), (6.1, 50.01))
    hike = Activity(
        user_id=me.id,
        source="gpx",
        name="Loop",
        start_date=datetime(2026, 5, 2, 3),
        raw_polyline=from_shape(
            LineString([(6, 50), (6, 50.05), (6.015, 50.05)]), 4326
        ),
    )
    session.add(hike)
    session.commit()
    return boat, ridge, crossing, hike


def test_trails_on_a_hike(client, three_trails):
    boat, ridge, _, hike = three_trails
    found = client.get(f"{API}/activities/{hike.id}/trails").json()
    assert [(t["trail"]["id"], t["is_whole"]) for t in found] == [
        (ridge.id, False),
        (boat.id, True),
    ]
    assert found[1]["share"] == pytest.approx(0.33, abs=0.03)
    assert all(t["trail"]["is_one_way"] for t in found)  # Said beside the lengths


def test_trails_sharing_a_path_are_offered_once(client, session, three_trails):
    boat, ridge, _, hike = three_trails
    line = from_shape(LineString([(6, 50.02), (6, 50.075)]), 4326)
    longer = CanonicalRoute(
        name="Ridge from further", geometry=line, length_m=TrailLine.of(line).length
    )
    session.add(longer)
    session.commit()

    url = f"{API}/activities/{hike.id}/trails"
    offered = [t["trail"]["id"] for t in client.get(url).json()]
    assert offered == [ridge.id, boat.id]  # Ridge was hiked more completely
    # The other can still be chosen
    assert client.post(url, json={"trail_ids": [longer.id]}).status_code == 200


def test_choosing_several_trails(client, session, three_trails):
    boat, ridge, crossing, hike = three_trails
    url = f"{API}/activities/{hike.id}/trails"
    assert client.post(url, json={"trail_ids": []}).status_code == 422
    assert client.post(url, json={"trail_ids": [crossing.id]}).status_code == 400

    body = {"trail_ids": [boat.id, ridge.id]}
    chosen = client.post(url, json=body)
    assert chosen.status_code == 200
    section_id, boat_id = chosen.json()["route_ids"]
    assert boat_id == boat.id
    assert session.get(CanonicalRoute, section_id).parent_id == ridge.id
    assert client.post(url, json=body).json() == chosen.json()  # Sent twice
    assert client.post(url, json={"trail_ids": [boat.id]}).status_code == 409

    hikes = _reload(session, Activity)
    assert len(hikes) == 2  # The recording, and one for the other trail
    (extra,) = [h for h in hikes if h.part_of_id]
    assert extra.canonical_route_id == boat.id and extra.raw_polyline is None
    assert extra.distance == pytest.approx(2224, abs=30)
    assert start_of(extra) == start_of(hike)

    # Both can be ranked, and hiding the hike hides both
    for route_id in (section_id, boat.id):
        params = {"route_id": route_id, "bucket": 3}
        ranked = client.post(f"{API}/ranking/initialize-with-bucket", params=params)
        assert ranked.json() == {"status": "success"}
    hike_id = {"activity_id": str(hike.id)}
    board = f"{API}/ranking/personal-leaderboard"
    assert len(client.get(board).json()["routes"]) == 2
    client.post(f"{API}/strava/ignore", params=hike_id)
    assert client.get(board).json()["routes"] == []
    assert len(client.get(f"{API}/strava/ignored").json()) == 1
    client.post(f"{API}/strava/restore", params=hike_id)
    assert len(client.get(board).json()["routes"]) == 2


def test_trails_of_someone_elses_hike(client, session, three_trails):
    boat, _, _, hike = three_trails
    other = User(display_name="Other", username="trails_other")
    session.add(other)
    session.flush()
    hike.user_id = other.id
    session.commit()
    url = f"{API}/activities/{hike.id}/trails"
    assert client.get(url).status_code == 404
    assert client.post(url, json={"trail_ids": [boat.id]}).status_code == 404


def test_failed_download_imports_nothing(monkeypatch):
    monkeypatch.setattr(osm, "RETRY_WAITS_S", (0, 0))
    calls = []

    def fail(*args, **kwargs):
        calls.append(1)
        raise ConnectionError("dropped")

    monkeypatch.setattr(osm.requests, "post", fail)
    with pytest.raises(osm.OverpassError):
        osm.seed_canonical_routes("50,5,51,7")
    assert len(calls) == 3


def test_unchecked_hikes_keep_their_names(client, session, me):
    """Saving the first one's suggestion must not blank the ones after it."""
    line = "SRID=4326;LINESTRING(0 0, 0.1 0.1)"
    for name in ("One", "Two", "Three"):
        session.add(Activity(user_id=me.id, name=name, raw_polyline=line))
    session.commit()
    board = client.get(f"{API}/ranking/personal-leaderboard").json()
    names = {hike["name"] for hike in board["unmatched_activities"]}
    assert names == {"One", "Two", "Three"}


def test_a_hike_named_only_at_its_end_starts_at_the_trailhead(session, jmt, add):
    """OpenStreetMap names Half Dome only from where it leaves the John Muir Trail."""
    named = TrailLine.of(osm.osm_element_to_line(element("Half Dome Trail")))
    route = add("Half Dome Trail")
    line = TrailLine.of(route.geometry)
    happy_isles = osm.APPROACHES[16315186][1]
    assert line.locate(*happy_isles) == (
        pytest.approx(0, abs=5),
        pytest.approx(0, abs=5),
    )
    assert tuple(line.points[-1]) == tuple(named.points[-1])  # The summit
    turn_off, _ = TrailLine.of(jmt.geometry).locate(*named.points[0])
    assert route.length_m == pytest.approx(turn_off + named.length, abs=5)
    assert line.is_one_way
    # Importing it again doesn't add the way there twice
    assert add("Half Dome Trail").id == route.id
    assert route.length_m == pytest.approx(turn_off + named.length, abs=5)


def test_a_hike_waits_for_the_trail_that_leads_to_it(session):
    both = [element("Half Dome Trail"), element("John Muir Trail")]
    assert import_trails(both, [], session) == 2
    route = session.exec(
        select(CanonicalRoute).where(CanonicalRoute.osm_id == 16315186)
    ).one()
    length = route.length_m
    assert length > 10_000

    # Its id is another one when it comes from paths with the same name
    member = {**element("Half Dome Trail")["members"][0], "ref": 16315186}
    again = {**element("Half Dome Trail"), "id": -16315186}
    again["members"] = [member, *again["members"][1:]]
    assert osm.import_trail(again, [], session).id == route.id
    assert route.length_m == pytest.approx(length, abs=5)


def test_the_way_there_alone_is_not_the_whole_hike(session, jmt, add):
    route = add("Half Dome Trail")
    (matched, _), _ = match(walk(part(route, 0, route.length_m)), session)
    assert matched.id == route.id
    whole, _ = match(walk(part(route, 0, route.length_m - 3200)), session)
    assert whole is None


def test_loops_are_not_one_way():
    square = [(0, 0), (0, 0.01), (0.01, 0.01), (0.01, 0)]
    assert TrailLine(square).is_one_way
    assert not TrailLine([*square, (0, 0.001)]).is_one_way


def facts(name, points):
    line = from_shape(LineString(points), 4326)
    found = line_facts(CanonicalRoute(name=name, geometry=line))
    return found["is_one_way"], found["loop_m"] and round(found["loop_m"], -2)


def test_a_name_does_not_make_a_loop():
    bend = [(0, 0), (0, 0.01), (0.01, 0.01), (0.01, 0)]
    assert facts("Ridge Trail", bend) == facts("Ridge Loop", bend) == (True, None)
    # Mapped with a small gap, it is still a loop
    assert facts("Ridge Trail", [*bend, (0, 0.001)]) == (False, None)


def test_a_path_to_a_loop():
    """Its loop is walked once and the path to it twice, whichever end it is mapped from."""
    path = [(0, 0), (0, 0.01)]
    loop = [(0, 0.01), (0.01, 0.01), (0.01, 0.02), (0, 0.02), (0, 0.01)]
    whole = [*path, *loop[1:]]
    for points in (whole, whole[::-1]):
        assert facts("Summit Trail", points) == facts("Summit Loop", points)
        assert facts("Summit Trail", points) == (True, 4400)
    # A whole loop has no path to it, also if it starts a little way off
    assert facts("Loop", loop) == (False, None)
    assert facts("Falls Trail", [(0, 0.009), *loop]) == (False, None)


def test_a_section_is_one_way_even_with_a_loop_in_it(session):
    points = [(0, 0), (0, 0.02), (0.01, 0.02), (0.01, 0.03), (0, 0.03), (0, 0.02)]
    trail = CanonicalRoute(
        name="Summit Trail", geometry=from_shape(LineString(points), 4326)
    )
    session.add(trail)
    session.flush()
    assert line_facts(trail)["loop_m"]
    section, _ = get_or_create_section(trail.id, 600, 6000, None, session)
    assert trail.shape == "lollipop"
    assert line_facts(section) == {
        "is_one_way": True,
        "loop_m": None,
        "loop_start_m": None,
        "is_open_loop": False,
        "bike_in_m": None,
        "shape": "out_and_back",
    }
