import io

from geoalchemy2.shape import to_shape
from PIL import Image

from app.api.v1.endpoints import photos
from app.services.review_photos import (
    AVATAR_SIDE,
    MAX_PER_REVIEW,
    MAX_SIDE,
    cleaned,
)
from tests.test_flow_fixes import API, add_hike, as_user, person, trail


def jpeg(width=2000, height=1000, gps=True) -> bytes:
    image = Image.new("RGB", (width, height), "green")
    exif = Image.Exif()
    if gps:
        exif[0x010F] = "SecretCamera"
    out = io.BytesIO()
    image.save(out, "JPEG", exif=exif)
    return out.getvalue()


def reviewed_hike(client, session, private=False):
    hiker = person(session, "hiker")
    route = trail(session)
    as_user(hiker)
    body = {"route_id": route.id, "hiked_on": "2026-05-01"}
    hike = client.post(f"{API}/activities/manual", json=body).json()["activity"]
    client.post(
        f"{API}/ranking/initialize-with-bucket",
        params={"route_id": route.id, "bucket": 3, "activity_id": hike["id"]},
        json={"is_private": private},
    )
    return hiker, route, hike


def upload(client, hike_id, data=None, spot=None):
    files = {"file": ("a.jpg", data or jpeg(), "image/jpeg")}
    fields = dict(zip(("lon", "lat"), spot)) if spot else None
    url = f"{API}/activities/{hike_id}/photos"
    return client.post(url, files=files, data=fields)


def test_a_photo_keeps_only_the_picture():
    with Image.open(io.BytesIO(cleaned(jpeg()))) as image:
        assert max(image.size) == MAX_SIDE
        assert not image.getexif()


def test_a_photo_shows_on_the_hike_and_the_trail(client, session):
    _, route, hike = reviewed_hike(client, session)

    added = upload(client, hike["id"])

    assert added.status_code == 200
    page = client.get(f"{API}/activities/{hike['id']}").json()
    assert [p["id"] for p in page["photos"]] == [added.json()["id"]]
    shown = client.get(f"{API}/ranking/route/{route.id}").json()["hiker_photos"]
    assert [p["id"] for p in shown] == [added.json()["id"]]
    picture = client.get(added.json()["url"])
    assert picture.headers["content-type"] == "image/jpeg"


def test_only_a_spot_on_the_trail_is_kept(client, session):
    _, route, hike = reviewed_hike(client, session)
    on_trail = list(to_shape(route.geometry).coords[0])[:2]
    elsewhere = [on_trail[0] + 0.02, on_trail[1] + 0.02]
    for spot in (on_trail, elsewhere, ["nan", "nan"], ["x", "y"], None):
        assert upload(client, hike["id"], spot=spot).status_code == 200

    photos_shown = client.get(f"{API}/activities/{hike['id']}").json()["photos"]

    assert [p["at"] for p in photos_shown].count(None) == 4
    assert [p["at"] for p in photos_shown if p["at"]] == [on_trail]
    public = client.get(f"{API}/ranking/route/{route.id}").json()["hiker_photos"]
    assert not any("at" in p for p in public)


def test_a_friends_only_photo_is_not_on_the_trail(client, session):
    _, route, hike = reviewed_hike(client, session, private=True)
    upload(client, hike["id"])

    assert client.get(f"{API}/ranking/route/{route.id}").json()["hiker_photos"] == []


def test_a_changed_address_is_refused(client, session):
    _, _, hike = reviewed_hike(client, session)
    url = upload(client, hike["id"]).json()["url"]

    assert client.get(url[:-1] + ("0" if url[-1] != "0" else "1")).status_code == 403


def test_only_the_hiker_adds_and_removes(client, session):
    hiker, _, hike = reviewed_hike(client, session)
    photo = upload(client, hike["id"]).json()
    as_user(person(session, "stranger"))

    assert upload(client, hike["id"]).status_code == 404
    assert client.delete(f"{API}/photos/{photo['id']}").status_code == 404

    as_user(hiker)
    assert client.delete(f"{API}/photos/{photo['id']}").status_code == 200
    assert client.get(photo["url"]).status_code == 404


def test_limits(client, session):
    _, _, hike = reviewed_hike(client, session)

    assert upload(client, hike["id"], b"not a picture").status_code == 400
    for _ in range(MAX_PER_REVIEW):
        assert upload(client, hike["id"], jpeg(20, 20)).status_code == 200
    assert upload(client, hike["id"], jpeg(20, 20)).status_code == 409


def test_an_unreviewed_hike_takes_no_photos(client, session):
    hiker = person(session, "hiker")
    route = trail(session)
    as_user(hiker)
    hike = add_hike(session, hiker.id, route.id)

    assert upload(client, hike.id).status_code == 409


def test_a_profile_picture_is_square_and_shown(client, session):
    hiker = person(session, "hiker")
    as_user(hiker)
    files = {"file": ("me.jpg", jpeg(), "image/jpeg")}

    url = client.put(f"{API}/me/avatar", files=files).json()["url"]

    with Image.open(io.BytesIO(client.get(url).content)) as image:
        assert image.size == (AVATAR_SIDE, AVATAR_SIDE)
    assert client.get(f"{API}/users/me").json()["avatar"] == url
    client.delete(f"{API}/me/avatar")
    assert client.get(url).status_code == 404


def test_too_many_uploads_are_refused(client, session, monkeypatch):
    monkeypatch.setattr(photos, "MAX_TRIES", 2)
    _, _, hike = reviewed_hike(client, session)

    codes = [upload(client, hike["id"], jpeg(20, 20)).status_code for _ in range(3)]

    assert codes == [200, 200, 429]
