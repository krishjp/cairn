"""Reading a downloaded file instead of asking the Overpass server."""

import hashlib
import subprocess

import pytest
from geoalchemy2.shape import from_shape
from shapely.geometry import LineString

from app import get_map as command
from app.models.models import CanonicalRoute
from app.services import osm, osm_files
from app.services.areas import set_areas
from app.services.osm_files import MapFileError, find_map, read_map

BBOX = "49.9,5.9,50.1,6.1"
OUTLINE = """test
1
   5.0 49.0
   7.0 49.0
   7.0 51.0
   5.0 51.0
   5.0 49.0
END
!2
   6.5 50.5
   6.6 50.5
   6.6 50.6
   6.5 50.5
END
END
"""
NODES = {
    # The trail, which begins at a road and goes on past the area
    5_000_000_001: (6.0, 50.0, {}),
    5_000_000_002: (6.0, 50.05, {}),
    5_000_000_003: (6.0, 50.2, {}),
    4: (6.01, 50.0, {}),
    5: (6.02, 50.0, {}),
    6: (6.02, 50.01, {}),
    # 71 and 214 m from it, at this latitude
    10: (6.001, 50.02, {"natural": "peak", "name": "Near Peak"}),
    11: (6.003, 50.02, {"natural": "peak", "name": "Far Peak"}),
    # Near enough for a trail to go on to, at 214 m, and too far at 357 m
    14: (6.003, 50.021, {"waterway": "waterfall", "name": "Near Falls"}),
    15: (6.005, 50.021, {"waterway": "waterfall", "name": "Far Falls"}),
    # Beside the part of the route that is past the area
    12: (6.001, 50.19, {"tourism": "viewpoint", "name": "Last View"}),
    13: (6.0005, 50.0, {"highway": "bus_stop"}),
    20: (6.0, 50.03, {}),
    21: (6.002, 50.03, {}),
    22: (6.002, 50.032, {}),
    30: (5.5, 49.5, {}),
    31: (6.5, 49.5, {}),
    32: (6.5, 50.4, {}),
    33: (5.5, 50.4, {}),
    42: (6.03, 50.01, {}),
    43: (6.03, 50.012, {}),
    40: (6.0008, 50.001, {}),
    41: (6.0009, 50.001, {}),
}
WAYS = {
    101: ([5_000_000_001, 5_000_000_002], {"highway": "path", "name": "Lake Trail"}),
    102: ([5_000_000_002, 5_000_000_003], {"highway": "path"}),
    103: ([5_000_000_001, 4], {"highway": "residential", "name": "Main Road"}),
    104: ([4, 5], {"highway": "residential", "name": "Other Road"}),
    105: ([4, 5_000_000_001], {"highway": "service", "access": "private"}),
    106: ([5_000_000_002, 6], {"highway": "path", "name": "Side Trail"}),
    107: ([5, 6], {"highway": "footway"}),
    108: ([20, 21, 22, 20], {}),
    109: ([30, 31, 32, 33, 30], {"leisure": "park", "name": "Big Park"}),
    110: ([40, 41], {"amenity": "parking", "highway": "service"}),
    111: ([42, 43], {"highway": "service", "motor_vehicle": "no"}),
}
RELATIONS = {
    201: ([(101, ""), (102, "")], {"route": "hiking", "name": "Long Walk"}),
    202: ([(101, ""), (999, "")], {"route": "hiking", "name": "Abroad"}),
    203: ([(108, "outer")], {"natural": "water", "name": "Lake"}),
    204: (
        [(109, "outer"), (998, "outer")],
        {"boundary": "protected_area", "name": "Border Forest"},
    ),
}


def tags_of(tags):
    return "".join(f'<tag k="{k}" v="{v}"/>' for k, v in tags.items())


@pytest.fixture
def map_file(tmp_path):
    """A small file, made as app.get_map makes one."""
    for tags in (RELATIONS[203][1], RELATIONS[204][1]):
        tags["type"] = "multipolygon"
    parts = ['<osm version="0.6">']
    for id, (lon, lat, tags) in sorted(NODES.items()):
        parts.append(f'<node id="{id}" version="1" lat="{lat}" lon="{lon}">')
        parts.append(tags_of(tags) + "</node>")
    for id, (nodes, tags) in WAYS.items():
        refs = "".join(f'<nd ref="{node}"/>' for node in nodes)
        parts.append(f'<way id="{id}" version="1">{refs}{tags_of(tags)}</way>')
    for id, (members, tags) in RELATIONS.items():
        refs = "".join(
            f'<member type="way" ref="{ref}" role="{role}"/>' for ref, role in members
        )
        parts.append(
            f'<relation id="{id}" version="1">{refs}{tags_of(tags)}</relation>'
        )
    source = tmp_path / "source.osm"
    source.write_text("".join(parts) + "</osm>")
    osm_files.MAPS.mkdir()
    file = osm_files.MAPS / "test.osm.pbf"
    osm_files.keep_what_is_used(source, file)
    (osm_files.MAPS / "test.poly").write_text(OUTLINE)
    return file


def names(elements, kind=None):
    return {e["tags"].get("name") for e in elements if kind in (None, e["type"])}


def test_reads_what_the_server_would_answer(map_file):
    found = read_map(map_file, BBOX, 0.03)

    long_walk = next(r for r in found.routes if r["id"] == 201)
    assert [m["ref"] for m in long_walk["members"]] == [101, 102]
    # Whole, also past the area, and with the tags that say if a path is closed
    assert long_walk["members"][1]["geometry"][-1] == {"lat": 50.2, "lon": 6.0}
    assert long_walk["members"][0]["tags"]["name"] == "Lake Trail"

    assert {e["id"] for e in found.paths} == {101, 106}
    assert names(found.context, "node") == {"Near Peak", "Near Falls", "Last View"}
    assert names(found.context, "way") == {"Lake Trail", "Side Trail"}
    (lake,) = [e for e in found.context if e["type"] == "relation"]
    assert lake["center"] == pytest.approx({"lat": 50.031, "lon": 6.001})


def test_reads_the_paths_of_a_name_and_the_routes(map_file):
    (way,), routes = osm_files.paths_named(map_file, {"lake trail", "main road"})
    assert (way["id"], way["tags"]["highway"]) == (101, "path")  # Not the road
    assert way["geometry"] == [
        pytest.approx({"lon": 6.0, "lat": 50.0}),
        pytest.approx({"lon": 6.0, "lat": 50.05}),
    ]
    ways = {r["tags"]["name"]: [m["ref"] for m in r["members"]] for r in routes}
    assert ways["Long Walk"] == [101, 102]


def test_finds_where_a_trail_can_be_reached(map_file):
    access = read_map(map_file, BBOX, 0.03).access

    # Not the private road, nor the one that doesn't meet the trail
    (road,) = [e for e in access if e["type"] == "way" and "center" not in e]
    assert road["tags"]["name"] == "Main Road"
    start = next(e for e in access if e["type"] == "node" and not e["tags"])
    assert (start["lat"], start["lon"]) == (50.0, 6.0) and start["id"] in road["nodes"]
    assert any(e["tags"].get("highway") == "bus_stop" for e in access)
    assert [e["id"] for e in access if "center" in e] == [110]


def test_knows_what_goes_past_the_end_of_the_file(map_file):
    found = read_map(map_file, BBOX, 0.03)

    assert found.cut_off == {202}
    assert found.cut_off_areas == ["Border Forest"]
    assert names(found.areas) == {"Big Park", "Border Forest"}


@pytest.fixture
def server(monkeypatch):
    """The questions that the server was asked. It answers none of them."""
    asked = []
    monkeypatch.setattr(osm, "_overpass", asked.append)
    monkeypatch.setattr(osm, "fetch_official_trails", lambda bbox: [])
    return asked


def test_an_import_uses_the_file(map_file, server):
    data = osm.fetch_map_data(BBOX)

    imported = {e["tags"]["name"] for e in data.elements}
    # Part of a route isn't imported as the whole, nor as a trail of its own
    assert "Long Walk" in imported and "Abroad" not in imported
    assert "test.osm.pbf" in data.source
    # Only asked for the forest that goes on in the next state
    assert len(server) == 1 and "is_in" in server[0]
    missing = " ".join(data.missing)
    assert "Abroad" in missing and "Border Forest" in missing
    assert not data.has_all_areas


@pytest.mark.parametrize("bbox", ["50.4,6.4,50.7,6.7", "50.9,5.9,51.1,6.1"])
def test_the_server_is_asked_outside_the_file(map_file, server, bbox):
    assert find_map(BBOX) == map_file and find_map(bbox) is None

    with pytest.raises(osm.OverpassError):
        osm.fetch_map_data(bbox)
    assert server


def test_the_server_is_asked_if_the_file_is_damaged(map_file, server):
    map_file.write_bytes(b"not a map")

    with pytest.raises(osm.OverpassError):
        osm.fetch_map_data(BBOX)
    assert server


def test_a_trail_keeps_its_park_if_the_file_has_part_of_it(session):
    line = from_shape(LineString([(6.0, 50.0), (6.0, 50.05)]), srid=4326)
    trail = CanonicalRoute(osm_id=1, name="Lake Trail", geometry=line, area="Forest")
    session.add(trail)
    session.flush()

    set_areas([], BBOX, session, are_all=False)
    assert trail.area == "Forest"
    set_areas([], BBOX, session)
    assert trail.area is None


@pytest.fixture
def geofabrik(map_file, monkeypatch):
    """Its files by address, to change in a test."""
    content = map_file.read_bytes()
    map_file.unlink()
    base = f"{command.SERVER}/europe/test"
    files = {
        f"{base}-latest.osm.pbf": content,
        f"{base}-latest.osm.pbf.md5": hashlib.md5(content).hexdigest().encode(),
        f"{base}.poly": OUTLINE.encode(),
    }

    class Response:
        def __init__(self, content):
            self.content, self.text = content, content.decode("latin-1")
            self.headers = {"Content-Length": str(len(content))}

        def __enter__(self):
            return self

        def __exit__(self, *_):
            pass

        def iter_content(self, size):
            yield self.content

    monkeypatch.setattr(command, "_get", lambda url, **_: Response(files[url]))
    return files


def test_downloads_a_map(geofabrik):
    path = command.get_map("europe/test", osm_files.MAPS)

    assert find_map(BBOX) == path
    assert {e["id"] for e in read_map(path, BBOX, 0.03).paths} == {101, 106}
    kept = {p.name for p in osm_files.MAPS.iterdir()} - {"test.poly"}
    assert kept == {"europe-test.osm.pbf", "europe-test.poly"}


def test_a_damaged_download_leaves_the_old_map(geofabrik):
    path = command.get_map("europe/test", osm_files.MAPS)
    old = path.read_bytes()
    geofabrik[f"{command.SERVER}/europe/test-latest.osm.pbf"] = b"half of it"

    with pytest.raises(MapFileError, match="damaged"):
        command.get_map("europe/test", osm_files.MAPS)

    assert path.read_bytes() == old
    assert not list(osm_files.MAPS.glob("*download*"))


def test_says_when_memory_ran_out(monkeypatch):
    killed = subprocess.CompletedProcess([], -9, "", "")
    monkeypatch.setattr(subprocess, "run", lambda *_, **__: killed)

    with pytest.raises(MapFileError, match="memory"):
        osm_files._osmium("extract")


def test_the_roads_closed_to_drivers_are_known_as_such(map_file):
    links = read_map(map_file, BBOX, 0.03).links
    assert {107, 111} <= {link["id"] for link in links}
    assert all(osm_files.is_link(link["tags"]) for link in links)


def test_finds_trails_to_places_a_tile_at_a_time(tmp_path):
    """Two peaks in different tiles, each 430 m along a path from a named trail."""
    nodes, ways, roads = [], [], []
    for i, lat in enumerate((50.0, 50.4)):
        a, b, c = 10 * i + 1, 10 * i + 2, 10 * i + 3
        nodes += [
            f'<node id="{a}" version="1" lat="{lat}" lon="6.0"/>',
            f'<node id="{b}" version="1" lat="{lat + 0.01}" lon="6.0"/>',
            f'<node id="{c}" version="1" lat="{lat + 0.01}" lon="6.006">'
            f'<tag k="natural" v="peak"/><tag k="name" v="Top {i}"/></node>',
        ]
        # A road past the start of the trail's far end from the peak
        nodes.append(f'<node id="{c + 1}" version="1" lat="{lat + 0.01}" lon="5.999"/>')
        roads.append(
            f'<way id="{c + 1}" version="1"><nd ref="{b}"/><nd ref="{c + 1}"/>'
            '<tag k="highway" v="tertiary"/></way>'
        )
        ways += [
            f'<way id="{a}" version="1"><nd ref="{a}"/><nd ref="{b}"/>'
            '<tag k="highway" v="path"/><tag k="name" v="Ridge"/></way>',
            f'<way id="{b}" version="1"><nd ref="{b}"/><nd ref="{c}"/>'
            '<tag k="highway" v="path"/></way>',
        ]

    def found(lines):
        source = tmp_path / "source.osm"
        source.write_text('<osm version="0.6">' + "".join(lines) + "</osm>")
        file = tmp_path / "test.osm.pbf"
        osm_files.keep_what_is_used(source, file)
        return osm_files.trails_to_places(file, "49.99,5.9,50.5,6.1")

    # A trail to a road is no road
    assert found(nodes + ways) == []
    # The map's ways are in order of their numbers
    in_order = sorted(ways + roads, key=lambda way: int(way.split('"')[1]))
    trails = found(nodes + in_order)

    assert {t["tags"]["name"] for t in trails} == {"Top 0", "Top 1"}
    assert [len(t["members"]) for t in trails] == [1, 1]
