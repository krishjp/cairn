"""
Previewing an import, imports at the same time, and imports that fail half way. These
save trails for real, since a second connection has to see them.
"""

import sys
import threading
import time
from datetime import date

import pytest
from geoalchemy2.shape import from_shape, to_shape
from shapely.geometry import LineString, Point
from sqlalchemy.exc import InternalError, OperationalError
from sqlmodel import Session, delete, func, or_, select, text

from app import add_areas, add_elevation, seed_osm
from app.core.db import engine
from app.models.models import (
    Activity,
    CanonicalRoute,
    ClosureSuggestion,
    ImportedArea,
    OfficialTrail,
    SectionSuggestion,
    TrailApproach,
    TrailElevation,
    TrailPoint,
    User,
    UserRouteRating,
)
from app.services import osm, preview
from app.services.elevation import elevation_from
from app.services.sections import get_or_create_section
from app.services.trail_line import TrailLine
from app.services.trail_lock import TrailsBusy, changing_trails

BBOX = "49.9,5.9,50.2,6.2"
IDS = range(990_001, 990_100)
# From a lake to a road 3.3 km south: imported again, it starts at the road
LAKE = [(6.0, 50.03), (6.0, 50.02), (6.0, 50.01), (6.0, 50.0)]
# The first part of a route that is longer now
RIDGE = [(6.05, 50.0), (6.05, 50.01)]
REST = [(6.05, 50.01), (6.05, 50.04)]
NEW = [(6.1, 50.0), (6.1, 50.05)]
CLOSED = [(6.15, 50.0), (6.15, 50.02)]


def points(line):
    return [{"lon": lon, "lat": lat} for lon, lat in line]


def way(id, name, line, **tags):
    tags = {"name": name, "highway": "path", **tags}
    return {"type": "way", "id": id, "tags": tags, "geometry": points(line)}


def node(id, at, **tags):
    return {"type": "node", "id": id, "lon": at[0], "lat": at[1], "tags": tags}


def paths():
    return [
        way(990_001, "Lake Trail", LAKE),
        way(990_002, "Ridge Trail", RIDGE),
        way(990_003, "Ridge Trail", REST),
        way(990_004, "New Trail", NEW),
        way(990_005, "Shut Trail", CLOSED, access="no"),
        way(990_006, "Same Ground Trail", NEW),
    ]


def routes():
    members = [
        {"type": "way", "ref": id, "role": "", "geometry": points(line)}
        for id, line in ((990_002, RIDGE), (990_003, REST))
    ]
    tags = {"name": "Ridge Trail", "route": "hiking"}
    return [{"type": "relation", "id": 990_050, "tags": tags, "members": members}]


CONTEXT = [node(1, (6.0, 50.021), name="Middle View", tourism="viewpoint")]
ACCESS = [
    node(2, LAKE[-1], amenity="parking"),
    node(3, RIDGE[0], amenity="parking"),
    node(4, NEW[0], amenity="parking"),
]
# Two trails that share a name
OFFICIAL = [
    {
        "properties": {"name": "Missing Trail", "sourceoriginator": "NPS"},
        "geometry": {"type": "LineString", "coordinates": [(lon, 50), (lon, 50.03)]},
    }
    for lon in (5.92, 5.95)
]
SOURCES = {
    "fetch_hiking_routes": routes,
    "fetch_named_paths": paths,
    "fetch_trail_context": lambda: CONTEXT,
    "fetch_access": lambda: ACCESS,
    "fetch_links": lambda: [],
    "fetch_official_trails": lambda: OFFICIAL,
    "fetch_areas": lambda: [],
}


@pytest.fixture(autouse=True)
def map_services(monkeypatch):
    for name, answer in SOURCES.items():
        monkeypatch.setattr(osm, name, lambda _, answer=answer: answer())


def ours():
    return CanonicalRoute.osm_id.in_([*IDS, *(-id for id in IDS)])


def clear():
    with Session(engine) as session:
        ids = session.exec(select(CanonicalRoute.id).where(ours())).all()
        its = or_(CanonicalRoute.id.in_(ids), CanonicalRoute.parent_id.in_(ids))
        everything = session.exec(select(CanonicalRoute.id).where(its)).all()
        for model in (UserRouteRating, Activity):
            session.exec(delete(model).where(model.canonical_route_id.in_(everything)))
        session.exec(delete(Activity).where(Activity.name == "import safety"))
        session.exec(delete(User).where(User.username == "import_safety"))
        names = ("Missing Trail", "Lake Trail", "Ridge Trail")
        session.exec(delete(OfficialTrail).where(OfficialTrail.name.in_(names)))
        session.exec(
            delete(CanonicalRoute).where(
                CanonicalRoute.id.in_(everything), CanonicalRoute.parent_id.is_not(None)
            )
        )
        session.exec(delete(CanonicalRoute).where(CanonicalRoute.id.in_(everything)))
        session.commit()


def set_up() -> dict[str, int]:
    """Two trails from an older import, one with a section, a rating and more."""
    clear()
    with Session(engine) as session:
        hiker = User(display_name="H", username="import_safety")
        session.add(hiker)
        ids = {}
        for id, name, line in (
            (990_001, "Lake Trail", LAKE),
            (990_002, "Ridge Trail", RIDGE),
        ):
            trail = CanonicalRoute(
                osm_id=id,
                name=name,
                geometry=from_shape(LineString(line), 4326),
                length_m=TrailLine(line).length,
            )
            session.add(trail)
            session.flush()
            ids[name] = trail.id
            session.add(UserRouteRating(user_id=hiker.id, canonical_route_id=trail.id))
        lake = ids["Lake Trail"]
        session.add(
            TrailPoint(
                route_id=lake, name="Middle View", kind="viewpoint", distance_m=1001
            )
        )
        section, _ = get_or_create_section(lake, 500, 1500, "Upper Lake", session)
        ids["section"] = section.id
        session.add(
            ClosureSuggestion(
                route_id=lake,
                source="Import Park",
                kind="caution",
                text="Closed from mile 0.5 to 1.",
                source_url="https://example.com",
                names=[],
                words="",
                parts=[[800.0, 1600.0]],
                seen_on=date(2026, 1, 1),
            )
        )
        line = TrailLine(LAKE)
        heights = [1000.0] * (int(line.length // 30) + 2)
        session.add(TrailElevation(route_id=lake, **elevation_from(line, heights)))
        for route_id, start, end in ((lake, 500, 1500), (ids["Ridge Trail"], 100, 900)):
            hike = Activity(user_id=hiker.id, name="import safety", source="manual")
            session.add(hike)
            session.flush()
            session.add(
                SectionSuggestion(
                    activity_id=hike.id, route_id=route_id, start_m=start, end_m=end
                )
            )
        session.commit()
        return ids


@pytest.fixture
def trails():
    yield set_up()
    clear()
    with Session(engine) as session:
        session.exec(delete(ImportedArea).where(ImportedArea.south == 49.9))
        session.commit()


def state() -> list:
    """Everything an import makes, without the ids of new rows."""
    with Session(engine) as session:
        routes = session.exec(select(CanonicalRoute).order_by(CanonicalRoute.id)).all()
        name = {route.id: route.name for route in routes}
        found = [
            (r.osm_id, r.name, r.aliases, name.get(r.parent_id), r.start_m, r.end_m)
            + (r.length_m, to_shape(r.geometry).wkt, r.area)
            for r in routes
        ]
        for model in (
            TrailPoint,
            TrailApproach,
            TrailElevation,
            OfficialTrail,
            ClosureSuggestion,
        ):
            for row in session.exec(select(model)).all():
                values = row.model_dump(
                    exclude={"id", "route_id", "created_at", "fetched_at"}
                )
                found.append((name.get(row.route_id), str(values)))
        suggested = session.exec(select(SectionSuggestion)).all()
        found += [(name.get(s.route_id), s.start_m, s.end_m) for s in suggested]
        found += [
            (name[r.canonical_route_id], r.rating_score)
            for r in session.exec(select(UserRouteRating)).all()
        ]
    return sorted(map(str, found))


def check_whole():
    """What is measured along a trail is where it was on the ground."""
    with Session(engine) as session:
        for section in session.exec(
            select(CanonicalRoute).where(CanonicalRoute.parent_id.is_not(None))
        ).all():
            parent = TrailLine.of(
                session.get(CanonicalRoute, section.parent_id).geometry
            )
            part = parent.slice(section.start_m, section.end_m)
            assert part.equals_exact(to_shape(section.geometry), 1e-6)
            assert {round(y, 4) for _, y in (part.coords[0], part.coords[-1])} == {
                50.0255,
                50.0165,
            }
        for point in session.exec(select(TrailPoint)).all():
            line = TrailLine.of(session.get(CanonicalRoute, point.route_id).geometry)
            at = Point(line.point_at(point.distance_m))
            assert at.distance(Point(6.0, 50.021)) < 0.0002
        for suggestion in session.exec(
            select(SectionSuggestion).where(SectionSuggestion.route_id.is_not(None))
        ).all():
            route = session.get(CanonicalRoute, suggestion.route_id)
            line = TrailLine.of(route.geometry)
            start = min(
                (line.point_at(at)[1] for at in (suggestion.start_m, suggestion.end_m)),
                key=lambda y: abs(y - 50.0255),
            )
            if route.name == "Lake Trail":
                assert start == pytest.approx(50.0255, abs=1e-3)
            else:
                assert line.length < 1200  # Still the short one


def sequences():
    names = ("canonical_routes", "trail_points", "official_trails")
    with engine.connect() as connection:
        return [
            connection.execute(text(f"select last_value, is_called from {n}_id_seq"))
            .one()
            ._tuple()
            for n in names
        ]


def temporary_left() -> int:
    """
    The temporary tables and indexes still there. The database drops a closed
    connection's own a moment after it closes, so this waits for that.
    """
    left = text("select count(*) from pg_class where relpersistence = 't'")
    deadline = time.monotonic() + 10
    while True:
        with engine.connect() as connection:
            count = connection.scalar(left)
        if not count or time.monotonic() > deadline:
            return count
        time.sleep(0.05)


# --- Preview ---


def test_a_preview_changes_nothing_and_says_what_an_import_would(trails, capsys):
    before, counters = state(), sequences()
    found = preview.preview_import(osm.fetch_map_data(BBOX))
    assert (state(), sequences()) == (before, counters)
    assert temporary_left() == 0

    said = preview.summary(found)
    assert "Trails added: 1. The longest, in miles one way:\n  New Trail, 3.46" in said
    assert "Ridge Trail: 0.69 -> 2.76 (1 rating, 0 hikes)" in said
    assert "start at the other end: 1\n  Lake Trail (1 rating, 0 hikes)" in said
    assert "2 about an official trail you don't have" in said
    assert "1 because it is closed to hikers\n" in said
    assert "Shut Trail" not in said
    assert "Shut Trail" in preview.summary(found, all_names=True)
    assert "LOST" not in said and "Sections" not in said

    # The import does just that
    osm.seed_canonical_routes(BBOX)
    with Session(engine) as session:
        after = {
            id: (t.name, t.parent_id, t.length_m, t.line.wkt)
            for id, t in preview._trails(session).items()
            if id in trails.values()
        }
    assert after == {
        id: (t.name, t.parent_id, t.length_m, t.line.wkt)
        for id, t in found.after.items()
        if id in trails.values()
    }
    # Afterwards there is nothing left to do
    said = preview.summary(preview.preview_import(osm.fetch_map_data(BBOX)))
    assert said.startswith("Trails added: 0\n\nNew questions for an admin: 0 (2 waited")
    assert "Turned" not in said and "Length" not in said


def test_nobody_waits_for_a_preview(trails, monkeypatch):
    """While it runs, the real trails can be locked, changed and rated."""
    checked = []
    real = preview.import_map_data

    def during(data, session, run):
        pid = session.scalar(select(func.pg_backend_pid()))
        session.commit()
        with engine.connect() as other:
            other.execute(text("set lock_timeout = 500"))
            held = (
                "select count(*) from pg_locks l join pg_class c on c.oid = l.relation "
                "join pg_namespace n on n.oid = c.relnamespace "
                "where l.pid = :pid and n.nspname = 'public'"
            )
            assert other.scalar(text(held), {"pid": pid}) == 0
            tables = ", ".join(model.__tablename__ for model in preview.COPIED)
            other.execute(text(f"lock table {tables} in access exclusive mode"))
            # Even now, since it only uses its copy
            count = real(data, session, run)
            other.rollback()
        checked.append(count)
        return count

    monkeypatch.setattr(preview, "import_map_data", during)
    preview.preview_import(osm.fetch_map_data(BBOX))
    assert checked == [3]


def test_the_database_refuses_a_preview_that_writes(trails, monkeypatch):
    def write(data, session, run):
        session.execute(text("update public.canonical_routes set name = 'x'"))

    monkeypatch.setattr(preview, "import_map_data", write)
    with pytest.raises(InternalError, match="read-only transaction"):
        preview.preview_import(osm.fetch_map_data(BBOX))


def test_the_command_previews(trails, monkeypatch, capsys):
    before = state()
    monkeypatch.setattr(sys, "argv", ["seed_osm", f"--bbox={BBOX}", "--dry-run"])
    monkeypatch.setattr(seed_osm, "enrich", lambda: pytest.fail("Not in a preview"))
    seed_osm.main()
    assert "PREVIEW. Nothing was changed." in capsys.readouterr().out
    assert state() == before
    monkeypatch.setattr(sys, "argv", ["seed_osm", "--sample", "--dry-run"])
    with pytest.raises(SystemExit):
        seed_osm.main()


# --- Two at the same time ---


def test_a_second_import_is_refused(trails, client, monkeypatch, capsys):
    before = state()
    monkeypatch.setattr(sys, "argv", ["seed_osm", f"--bbox={BBOX}"])
    with changing_trails():
        with pytest.raises(TrailsBusy):
            osm.seed_canonical_routes(BBOX)
        with pytest.raises(SystemExit, match="Nothing was done"):
            seed_osm.main()
        with pytest.raises(TrailsBusy):
            preview.preview_import(osm.fetch_map_data(BBOX))
    assert state() == before
    assert osm.seed_canonical_routes(BBOX) == 3


def test_an_import_holds_nothing_while_it_fetches(trails, monkeypatch):
    def fetch(_):
        with engine.connect() as other:
            open_ones = (
                "select count(*) from pg_stat_activity where xact_start is not null "
                "and datname = current_database() and pid <> pg_backend_pid() "
                "and backend_type = 'client backend'"
            )
            assert other.scalar(text(open_ones)) == 0
        return ACCESS

    monkeypatch.setattr(osm, "fetch_access", fetch)
    assert osm.seed_canonical_routes(BBOX) == 3
    preview.preview_import(osm.fetch_map_data(BBOX))


def test_hikers_can_rate_a_trail_while_it_is_imported(trails, monkeypatch):
    rated = []
    real = osm.move_sections

    def during(route, *args):
        if route.id != trails["Lake Trail"]:  # Gets another osm_id, a stronger lock
            return real(route, *args)
        with Session(engine) as other:
            other.exec(text("set local lock_timeout = 500"))
            hiker = other.exec(
                select(User).where(User.username == "import_safety")
            ).one()
            hike = Activity(
                user_id=hiker.id,
                canonical_route_id=route.id,
                name="import safety",
                source="manual",
            )
            other.add(hike)
            other.commit()
        # Nobody can add a section to the old line, though
        with Session(engine) as other, pytest.raises(OperationalError):
            other.exec(text("set local lock_timeout = 100"))
            get_or_create_section(route.id, 0, 900, None, other)
        rated.append(route.id)
        return real(route, *args)

    monkeypatch.setattr(osm, "move_sections", during)
    osm.seed_canonical_routes(BBOX)
    assert rated == [trails["Lake Trail"]]


def test_heights_can_be_added_during_an_import(trails, monkeypatch):
    """Those for a line that the import changed meanwhile aren't saved."""

    def fetch(line):
        osm.seed_canonical_routes(BBOX)
        return [5.0] * (int(line.length // 30) + 2)

    ridge = trails["Ridge Trail"]
    monkeypatch.setattr(add_elevation, "trails_to_do", lambda _: [ridge])
    monkeypatch.setattr(add_elevation, "fetch_heights", fetch)
    with Session(engine) as session:
        add_elevation.add_elevation(session)
        assert session.get(TrailElevation, ridge) is None


# --- Failing half way ---


@pytest.mark.parametrize("name", ["fetch_hiking_routes", "fetch_named_paths"])
def test_without_the_trails_nothing_is_imported(trails, monkeypatch, name):
    before = state()
    monkeypatch.setattr(osm, name, lambda _: None)
    with pytest.raises(osm.OverpassError):
        osm.seed_canonical_routes(BBOX)
    assert state() == before


@pytest.mark.parametrize(
    "name",
    ["fetch_trail_context", "fetch_access", "fetch_official_trails", "fetch_areas"],
)
def test_the_next_import_adds_what_was_missing(trails, monkeypatch, name):
    osm.seed_canonical_routes(BBOX)
    whole = state()
    set_up()
    with monkeypatch.context() as patch:
        patch.setattr(osm, name, lambda _: None)
        assert osm.fetch_map_data(BBOX).missing
        osm.seed_canonical_routes(BBOX)
    check_whole()
    osm.seed_canonical_routes(BBOX)
    assert state() == whole


@pytest.mark.parametrize("name", list(SOURCES))
def test_stopping_during_the_fetch_changes_nothing(trails, monkeypatch, name):
    before = state()

    def stop(_):
        raise KeyboardInterrupt

    monkeypatch.setattr(osm, name, stop)
    with pytest.raises(KeyboardInterrupt):
        osm.seed_canonical_routes(BBOX)
    assert state() == before
    with changing_trails():  # The next one isn't refused
        pass


def test_stopping_at_any_save_is_mended_by_the_next_import(trails, monkeypatch):
    osm.seed_canonical_routes(BBOX)
    whole = state()
    real, stopped_at = Session.commit, 0
    while True:
        set_up()
        saves = 0

        def commit(session):
            nonlocal saves
            saves += 1
            if saves > stopped_at:
                raise KeyboardInterrupt
            real(session)

        with monkeypatch.context() as patch:
            patch.setattr(Session, "commit", commit)
            try:
                osm.seed_canonical_routes(BBOX)
                break
            except KeyboardInterrupt:
                pass
        check_whole()
        osm.seed_canonical_routes(BBOX)
        assert state() == whole, f"stopped at save {stopped_at + 1}"
        stopped_at += 1
    assert stopped_at >= 6


def test_a_database_restart_is_mended_by_the_next_import(trails, monkeypatch, capsys):
    osm.seed_canonical_routes(BBOX)
    whole = state()
    set_up()
    real, calls = osm.import_trail, []

    def cut_off(element, context, session, run=None):
        calls.append(element)
        if len(calls) == 2:
            pid = session.scalar(select(func.pg_backend_pid()))
            with engine.connect() as other:
                other.execute(select(func.pg_terminate_backend(pid, 5000)))
        return real(element, context, session, run)

    monkeypatch.setattr(sys, "argv", ["seed_osm", f"--bbox={BBOX}"])
    with monkeypatch.context() as patch:
        patch.setattr(osm, "import_trail", cut_off)
        with pytest.raises(SystemExit, match="Run the same command again"):
            seed_osm.main()
    check_whole()
    osm.seed_canonical_routes(BBOX)
    assert state() == whole


def test_descriptions_are_fetched_without_an_open_transaction(trails, monkeypatch):
    from app import enrich_routes

    def look(*_):
        with engine.connect() as other:
            other.execute(text("set lock_timeout = 500"))
            other.execute(text("lock table canonical_routes in access exclusive mode"))
            other.rollback()

    monkeypatch.setattr(
        enrich_routes, "fetch_wikipedia_summary", lambda *_: look() or "A lake."
    )
    monkeypatch.setattr(enrich_routes, "find_photos", lambda *_: look() or [])
    enrich_routes.enrich()
    with Session(engine) as session:
        route = session.get(CanonicalRoute, trails["Lake Trail"])
        assert (route.description, route.images) == ("A lake.", [])


def test_parks_are_not_looked_up_during_an_import(trails):
    """add_areas takes the same lock, from its own process."""
    held, release = threading.Event(), threading.Event()

    def hold():
        with changing_trails():
            held.set()
            release.wait(10)

    thread = threading.Thread(target=hold)
    thread.start()
    held.wait(10)
    try:
        with pytest.raises(SystemExit, match="Another import"):
            add_areas.main()
    finally:
        release.set()
        thread.join()
