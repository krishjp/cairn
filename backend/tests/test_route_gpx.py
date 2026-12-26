"""Taking a trail out as GPX, and bringing a planned route in."""

from geoalchemy2.shape import from_shape
from shapely.geometry import LineString

from app.models.models import CanonicalRoute, TrailPoint, User
from app.services.gpx import parse_planned

API = "/api/v1"


def upload(client, text):
    files = {"file": ("plan.gpx", text.encode(), "application/gpx+xml")}
    return client.post(f"{API}/routes/plan", files=files)


def signed_in(session):
    session.add(User(display_name="Ana", username="ana"))
    session.flush()


def test_a_trail_goes_out_and_comes_back(client, session):
    signed_in(session)
    line = from_shape(LineString([(6, 50), (6, 50.01), (6.001, 50.02)]), srid=4326)
    trail = CanonicalRoute(name="A <b> & c", geometry=line, length_m=2226)
    session.add(trail)
    session.flush()
    session.add(TrailPoint(route_id=trail.id, name="Top", kind="peak", distance_m=1112))

    response = client.get(f"{API}/routes/{trail.id}/gpx")

    assert response.headers["content-type"].startswith("application/gpx+xml")
    assert "<name>A &lt;b&gt; &amp; c</name>" in response.text
    assert "<name>Top</name><type>peak</type>" in response.text
    assert "OpenStreetMap" in response.text
    name, points = parse_planned(response.text.encode())
    assert name == "A <b> & c"
    assert points == [(6.0, 50.0), (6.0, 50.01), (6.001, 50.02)]


def test_a_planned_route_needs_no_times_and_is_not_saved(client, session):
    signed_in(session)
    gpx = (
        '<gpx version="1.1"><rte><name>Loop</name>'
        '<rtept lat="50" lon="6"/><rtept lat="50.01" lon="6"/></rte></gpx>'
    )

    found = upload(client, gpx).json()

    assert found["name"] == "Loop"
    assert round(found["length_m"]) == 1112
    assert [p[:2] for p in found["line"]] == [[6.0, 50.0], [6.0, 50.01]]
    assert "<trkpt" in found["gpx"]


def test_files_without_a_route_are_refused(client, session):
    signed_in(session)
    for text in ["not xml", "<gpx/>", '<!DOCTYPE x [<!ENTITY a "a">]><gpx/>']:
        assert upload(client, text).status_code == 400


def test_a_route_file_can_be_as_big_as_a_hike(client, session):
    signed_in(session)
    steps = "".join(f'<trkpt lat="{50 + i / 1e5:.5f}" lon="6"/>' for i in range(40_000))

    found = upload(client, f"<gpx><trk><trkseg>{steps}</trkseg></trk></gpx>")

    assert found.status_code == 200
