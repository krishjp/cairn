"""Admins rename trails, and imports leave their names alone."""

from geoalchemy2.shape import from_shape
from shapely.geometry import LineString

from app.api.deps import get_current_admin_user
from app.main import app
from app.models.models import CanonicalRoute, User
from app.services.osm import import_trail

API = "/api/v1"


def element(name):
    points = [{"lon": 6, "lat": 50}, {"lon": 6, "lat": 50.02}]
    return {"id": 77, "type": "way", "tags": {"name": name}, "geometry": points}


def test_a_new_name_stays_through_an_import(client, session):
    admin = User(display_name="Ana", username="ana", is_admin=True)
    session.add(admin)
    session.flush()
    app.dependency_overrides[get_current_admin_user] = lambda: admin
    line = from_shape(LineString([(6, 50), (6, 50.02)]), srid=4326)
    trail = CanonicalRoute(name="Cloud Trail", osm_id=77, geometry=line, length_m=2224)
    session.add(trail)
    session.flush()
    url = f"{API}/admin/trails/{trail.id}/name"

    assert client.put(url, json={"name": "  ab "}).status_code == 422
    given = client.put(url, json={"name": " Cloud Trail from Sunrise "})
    assert given.json() == {"name": "Cloud Trail from Sunrise"}
    assert trail.map_name == "Cloud Trail"

    route = import_trail(element("Cloud Trail"), None, session)

    assert route.id == trail.id
    assert route.name == "Cloud Trail from Sunrise"
    assert "Cloud Trail" in route.aliases.split("\n")

    # Given its own name back, imports name it again
    client.put(url, json={"name": "Cloud Trail"})
    assert trail.map_name is None
