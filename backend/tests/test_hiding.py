"""Hiding trails that are made for bikes, skis or the staff of a resort."""

import pytest
from geoalchemy2.shape import from_shape
from shapely.geometry import LineString

from app import inactive_trails
from app.models.models import Bookmark, CanonicalRoute, OfficialTrail, User
from app.services import hiding, osm, osm_files
from app.services.trail_rules import why_not_a_walk

# 3.3 km. 0.01 degrees of latitude is 1112 m.
LINE = [(6.0, 50.0), (6.0, 50.01), (6.0, 50.02), (6.0, 50.03)]
ONE_WAY = {"oneway:bicycle": "yes"}


def member(line, id=901, **tags):
    points = [{"lon": lon, "lat": lat} for lon, lat in line]
    tags = {"highway": "path", **tags}
    return {"type": "way", "ref": id, "role": "", "tags": tags, "geometry": points}


def trail(*members, id=-901, name="Canyon Trail"):
    """As with_named_trails puts it together, or a mapped hike if its id is positive."""
    tags = {"name": name}
    return {"type": "relation", "id": id, "tags": tags, "members": list(members)}


@pytest.mark.parametrize(
    "name,tags,why",
    [
        ("Canyon", {}, None),
        ("Canyon", {"bicycle": "designated"}, None),
        ("Canyon", ONE_WAY, "one-way for bikes"),
        ("Canyon", {"oneway": "yes"}, "one-way for bikes"),
        ("Canyon", {"oneway": "yes", "highway": "track"}, None),
        ("Canyon", {**ONE_WAY, "foot": "designated"}, None),
        ("Canyon", {**ONE_WAY, "sac_scale": "hiking"}, None),
        ("Canyon", {**ONE_WAY, "route": "hiking"}, None),
        ("Canyon", {"mtb:scale:imba": "3"}, "a hard bike trail"),
        ("Canyon", {"mtb:scale:imba": "3", "foot": "yes"}, None),
        ("Canyon", {"mtb:scale:imba": "3", "bicycle": "yes"}, None),
        ("Canyon Trail", {"mtb:scale:imba": "3"}, None),
        (
            "Canyon Trail",
            {"mtb:scale:imba": "3", "bicycle": "designated"},
            "a hard bike trail",
        ),
        ("Canyon", {"mtb:scale:imba": "2"}, None),
        ("Canyon", {"mtb:scale:imba": "4", "bicycle": "no"}, None),
        ("Canyon", {"mtb:type": "downhill"}, "a downhill bike line"),
        ("Canyon", {"foot": "discouraged"}, "not for walkers"),
        ("Canyon", {"highway": "cycleway"}, "a bike path"),
        ("Canyon", {"highway": "cycleway", "foot": "yes"}, None),
        ("Canyon", {"highway": "track", "piste:type": "downhill"}, "a ski run"),
        ("Canyon", {"piste:type": "downhill"}, None),
        ("Dino Flow Trail", {}, "named as a bike or disc golf trail"),
        ("Lower DH", {"foot": "yes"}, "named as a bike or disc golf trail"),
        ("Lift Service Road", {"highway": "track"}, "a service road"),
        ("Lift Service Road", {}, None),
        ("Fire Lookout Access Road", {"highway": "track"}, None),
        ("Waldron Trail Access Road", {"highway": "track"}, None),
        ("Canyon Trail via Pit Access Road", {"highway": "track"}, None),
    ],
)
def test_what_is_not_a_walk(name, tags, why):
    assert why_not_a_walk(trail(member(LINE, **tags), name=name)) == why


def test_a_short_part_for_bikes_hides_nothing():
    bikes, rest = member(LINE[:2], **ONE_WAY), member(LINE[1:], 902)
    assert why_not_a_walk(trail(bikes, rest)) is None
    bikes, rest = member(LINE[:3], **ONE_WAY), member(LINE[2:], 902)
    assert why_not_a_walk(trail(bikes, rest)) == "one-way for bikes"


def test_a_mapped_hike_is_never_hidden():
    assert why_not_a_walk(trail(member(LINE, **ONE_WAY), id=77)) is None


def add(session, name="Canyon Trail", line=LINE, **fields):
    route = CanonicalRoute(
        name=name, geometry=from_shape(LineString(line), 4326), **fields
    )
    session.add(route)
    session.flush()
    return route


def imported(session, **tags):
    osm.import_trails([trail(member(LINE, **tags))], None, session)


def test_an_import_hides_a_new_one(session):
    imported(session, **ONE_WAY)
    route = session.query(CanonicalRoute).filter_by(osm_id=-901).one()
    assert route.is_inactive is True


@pytest.mark.parametrize(
    "fields,after",
    [
        ({}, True),
        ({"is_inactive": False}, False),  # Shown by somebody
        ({"article_views": 12}, None),
        ({"description_source": "https://example.com/Canyon"}, None),
        ({"images": [{"url": "a.jpg"}]}, None),
    ],
)
def test_an_import_hides_one_we_have_unless_it_is_known(session, fields, after):
    route = add(session, osm_id=-901, **fields)
    imported(session, **ONE_WAY)
    session.refresh(route)
    assert route.is_inactive is after


FAR = [(7.0, y) for _, y in LINE]


def path(line, id, name="Canyon Trail", **tags):
    found = member(line, id, name=name, **tags)
    return {"type": "way", "id": id, **{k: found[k] for k in ("tags", "geometry")}}


@pytest.fixture
def downloaded(monkeypatch):
    """A map file with one bike trail. Add to its paths and hiking routes."""
    osm_files.MAPS.mkdir()
    (osm_files.MAPS / "test.osm.pbf").write_bytes(b"")
    paths = [
        path(LINE[:3], 901, **ONE_WAY),
        path(LINE[2:], 902),
        # Of the same name somewhere else, which would tip the balance
        path(FAR, 950),
    ]
    routes = []
    monkeypatch.setattr(osm_files, "paths_named", lambda *_: (paths, routes))
    return paths, routes


def test_finds_those_we_have_with_the_other_ways_to_them(session, downloaded):
    route = add(session, osm_id=-901)
    start = [(6.02, 50.0), *LINE]
    other = add(session, "Canyon Trail via Mill Road", start)
    add(session, "Canyon Trail via Far Road", FAR)
    add(session, "Canyon Trail", FAR, osm_id=-950)
    known = add(session, "Canyon Trail via Lake", start, article_views=5)
    # From the same place, but another trail
    add(session, "Canyon Trail via Creek", [LINE[0], (6.05, 50.0)])
    official = add(session, "Canyon Trail", start)
    row = OfficialTrail(
        source="usfs",
        name="Canyon Trail",
        line=start,
        length_m=100,
        route_id=official.id,
    )
    session.add(row)
    session.flush()

    found = hiding.bikes_and_skis(session)

    assert {r.id for r, _ in found} == {route.id, other.id}
    assert {why for _, why in found} == {"one-way for bikes"}
    assert known.is_inactive is None and route.is_inactive is None


def test_puts_trails_together_as_imports_do(session, downloaded):
    paths, routes = downloaded
    route = add(session, osm_id=-901)
    assert [r for r, _ in hiding.bikes_and_skis(session)] == [route]
    # The rest of it, written another way
    longer = path([LINE[3], (6.0, 50.06)], 903, "canyon trail ")
    paths.append(longer)
    assert hiding.bikes_and_skis(session) == []
    # Closed parts, and a trail beside it, aren't in it
    longer["tags"]["foot"] = "no"
    assert [r for r, _ in hiding.bikes_and_skis(session)] == [route]
    paths[-1] = path([(x + 0.0015, y) for x, y in LINE], 904)
    assert [r for r, _ in hiding.bikes_and_skis(session)] == [route]
    # Mapped as a hike since we have it
    routes.append(
        {"tags": {"name": "Canyon Trail"}, "members": [{"type": "way", "ref": 902}]}
    )
    assert hiding.bikes_and_skis(session) == []


def test_knows_a_trail_whose_number_changed(session, downloaded):
    route = add(session, osm_id=-901)
    downloaded[0].append(path([LINE[0], (6.0, 49.999)], 900, **ONE_WAY))
    assert [r for r, _ in hiding.bikes_and_skis(session)] == [route]


def test_a_trail_across_a_border_counts_whole(session, downloaded, monkeypatch):
    add(session, osm_id=-901)
    paths, routes = downloaded
    longer = [path(LINE[2:], 902), path([LINE[3], (6.0, 50.09)], 903)]
    files = {"test.osm.pbf": paths[:1], "wide.osm.pbf": paths[:1] + longer}
    (osm_files.MAPS / "wide.osm.pbf").write_bytes(b"")
    monkeypatch.setattr(
        osm_files, "paths_named", lambda file, _: (files[file.name], routes)
    )
    assert hiding.bikes_and_skis(session) == []


def test_leaves_what_somebody_showed_or_likes(session, downloaded):
    add(session, osm_id=-901, is_inactive=False)
    assert hiding.bikes_and_skis(session) == []


def test_one_somebody_hiked_rated_or_saved_is_liked(session):
    route = add(session, osm_id=-901)
    assert not hiding.is_liked(route, session)
    user = User(username="walker")
    session.add(user)
    session.flush()
    session.add(Bookmark(user_id=user.id, canonical_route_id=route.id))
    session.flush()
    assert hiding.is_liked(route, session)


def test_one_somebody_hiked_a_part_of_is_liked(session):
    route = add(session, osm_id=-901)
    part = add(session, "Steps", parent_id=route.id, start_m=0, end_m=900)
    user = User(username="walker")
    session.add(user)
    session.flush()
    session.add(Bookmark(user_id=user.id, canonical_route_id=part.id))
    session.flush()
    assert hiding.is_liked(route, session)


def test_the_command_hides_nothing_on_a_dry_run(session, downloaded, monkeypatch):
    route = add(session, osm_id=-901)

    class Same:
        def __init__(self, engine):
            pass

        def __enter__(self):
            return session

        def __exit__(self, *_):
            pass

    monkeypatch.setattr(inactive_trails, "Session", Same)
    monkeypatch.setattr(session, "commit", session.flush)
    args = ["inactive_trails", "--bikes-and-skis"]
    monkeypatch.setattr("sys.argv", [*args, "--dry-run"])
    inactive_trails.main()
    assert route.is_inactive is None
    monkeypatch.setattr("sys.argv", args)
    inactive_trails.main()
    assert route.is_inactive is True


def test_all_paths_of_a_park_in_one_route_are_hidden(session):
    # Three paths from one place, of which a walk has two at most
    arms = [[(-120, 40), (-120 + x, 40 + y)] for x, y in ((0.02, 0), (0, 0.02))]
    arms += [[(-120, 40), (-120.02, 40)], [(-120, 40), (-120, 39.98)]]
    paths = [member(arm, id=id) for id, arm in enumerate(arms, 1)]

    def why(name, *members):
        return why_not_a_walk(trail(*members, id=77, name=name))

    assert why("Ohiopyle Hiking", *paths) == "a network of paths"
    assert why("Pipestone Loop Trails", *paths) == "a network of paths"
    # A hike with side paths, and a park's only path
    assert why("Laurel Highlands Hiking Trail", *paths) is None
    assert why("Dog Mountain Trails", paths[0], paths[2]) is None
