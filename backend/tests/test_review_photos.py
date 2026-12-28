import io

import pytest
from geoalchemy2.shape import to_shape
from PIL import Image

from app.api.v1.endpoints import photos
from app.services import photo_quality, review_photos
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
    assert [p["hike"] for p in shown] == [hike["id"]]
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


def test_the_best_photo_is_the_cover(client, session, monkeypatch):
    _, route, hike = reviewed_hike(client, session)
    scores = iter([0.4, 0.8, 0.83])
    monkeypatch.setattr(photos, "quality", lambda data: next(scores))
    poor, good, _ = [upload(client, hike["id"]).json()["id"] for _ in range(3)]

    shown = client.get(f"{API}/ranking/route/{route.id}").json()["hiker_photos"]

    # The last is scarcely better than the good one, so the cover stays
    assert shown[0]["id"] == good
    assert poor in [p["id"] for p in shown[1:]]


def test_a_photo_of_a_face_ranks_lower(monkeypatch):
    without = photo_quality.quality(jpeg())
    monkeypatch.setattr(photo_quality, "widest_face", lambda image: 0.3)

    assert photo_quality.quality(jpeg()) < without / 2


def test_the_models_score_a_photo_the_same_every_time():
    first = photo_quality.quality(jpeg())

    assert 0 <= first <= 1
    assert photo_quality.quality(jpeg()) == first


def scored(client, monkeypatch, hike, *scores):
    """Adds a photo of each score to a hike, and returns their ids."""
    left = iter(scores)
    monkeypatch.setattr(photos, "quality", lambda data: next(left))
    return [upload(client, hike["id"]).json()["id"] for _ in scores]


def on_trail(client, route):
    shown = client.get(f"{API}/ranking/route/{route.id}").json()["hiker_photos"]
    return [p["id"] for p in shown]


def test_a_removed_cover_gives_way_to_the_next_best(client, session, monkeypatch):
    _, route, hike = reviewed_hike(client, session)
    fair, best, poor = scored(client, monkeypatch, hike, 0.6, 0.9, 0.2)
    assert on_trail(client, route)[0] == best

    client.delete(f"{API}/photos/{best}")

    assert on_trail(client, route) == [fair, poor]


def test_friends_only_photos_lose_the_cover_until_public(client, session, monkeypatch):
    _, route, hike = reviewed_hike(client, session)
    [best] = scored(client, monkeypatch, hike, 0.9)
    comment = f"{API}/ranking/comment/{route.id}"

    client.put(comment, json={"is_private": True})
    assert on_trail(client, route) == []
    client.put(comment, json={"is_private": False})

    assert on_trail(client, route) == [best]


def test_the_cover_stays_however_many_come_after(client, session, monkeypatch):
    _, route, hike = reviewed_hike(client, session)
    monkeypatch.setattr(review_photos, "MAX_ON_TRAIL", 2)
    best, *_ = scored(client, monkeypatch, hike, 0.9, 0.3, 0.3, 0.3)

    shown = on_trail(client, route)

    assert shown[0] == best
    assert len(shown) == 2


def test_the_feed_shows_a_hikes_photos_to_those_who_may_see_it(client, session):
    hiker, _, hike = reviewed_hike(client, session)
    added = upload(client, hike["id"]).json()["id"]

    [post] = client.get(f"{API}/strava/feed").json()["activities"]

    assert [(p["id"], p["hike"]) for p in post["photos"]] == [(added, hike["id"])]
    assert client.get(post["photos"][0]["url"]).status_code == 200
    as_user(person(session, "stranger"))
    assert client.get(f"{API}/strava/feed").json()["activities"] == []


def test_reviews_carry_photos_with_a_small_copy(client, session):
    hiker, route, hike = reviewed_hike(client, session)
    said = {"public_comment": "Lovely"}
    client.put(f"{API}/ranking/comment/{route.id}", json=said).raise_for_status()
    upload(client, hike["id"])

    page = client.get(f"{API}/ranking/route/{route.id}").json()

    [review], [mine] = page["reviews"]["global"], page["my_reviews"]
    assert len(review["photos"]) == 1 and review["photos"] == mine["photos"]
    small = client.get(review["photos"][0]["preview"])
    with Image.open(io.BytesIO(small.content)) as image:
        assert max(image.size) == review_photos.PREVIEW_SIDE
    changed = review["photos"][0]["preview"].replace("signature=", "signature=0")
    assert client.get(changed).status_code == 403


def test_my_rankings_show_the_photos_of_a_trail(client, session):
    _, route, hike = reviewed_hike(client, session)
    added = upload(client, hike["id"]).json()["id"]

    listed = client.get(f"{API}/ranking/personal-leaderboard").json()["routes"]

    [mine] = [r for r in listed if r["id"] == route.id]
    assert [(p["id"], p["hike"]) for p in mine["photos"]] == [(added, hike["id"])]
    assert mine["photos"][0]["preview"].endswith("size=preview")


def test_a_later_hike_without_photos_keeps_them_on_the_post(client, session):
    _, route, hike = reviewed_hike(client, session)
    added = upload(client, hike["id"]).json()["id"]
    body = {"route_id": route.id, "hiked_on": "2026-05-02"}
    later = client.post(f"{API}/activities/manual", json=body).json()["activity"]

    [post] = client.get(f"{API}/strava/feed").json()["activities"]

    assert post["id"] == later["id"]
    assert [p["id"] for p in post["photos"]] == [added]


def test_the_trail_page_lists_every_hike_of_your_own(client, session):
    _, route, hike = reviewed_hike(client, session)
    body = {"route_id": route.id, "hiked_on": "2026-05-02"}
    later = client.post(f"{API}/activities/manual", json=body).json()["activity"]

    mine = client.get(f"{API}/ranking/route/{route.id}").json()["my_hikes"]

    assert [h["activity_id"] for h in mine] == [later["id"], hike["id"]]
    assert mine[0]["review"] is None
    assert mine[1]["review"]["activity_id"] == hike["id"]


def test_a_review_of_only_photos_shows_on_the_trail(client, session):
    hiker, route, hike = reviewed_hike(client, session)
    hiker.is_private = True  # Its public reviews stay public
    session.commit()
    stranger = person(session, "stranger")

    as_user(stranger)
    page = client.get(f"{API}/ranking/route/{route.id}").json()
    assert page["reviews"]["global"] == []  # Nothing written and no photo

    as_user(hiker)
    upload(client, hike["id"]).raise_for_status()
    as_user(stranger)
    [review] = client.get(f"{API}/ranking/route/{route.id}").json()["reviews"]["global"]

    assert review["text"] == "" and len(review["photos"]) == 1


def test_a_private_review_of_only_photos_stays_off(client, session):
    _, route, hike = reviewed_hike(client, session, private=True)
    upload(client, hike["id"]).raise_for_status()

    as_user(person(session, "stranger"))
    page = client.get(f"{API}/ranking/route/{route.id}").json()

    assert page["reviews"]["global"] == []


@pytest.mark.parametrize("who_blocks", ["viewer", "hiker"])
def test_a_block_takes_the_photos_off_the_trail(client, session, who_blocks):
    hiker, route, hike = reviewed_hike(client, session)
    photo = upload(client, hike["id"]).json()
    viewer = person(session, "viewer")
    blocker, blocked = (viewer, hiker) if who_blocks == "viewer" else (hiker, viewer)
    as_user(blocker)
    assert client.post(f"{API}/blocks/{blocked.id}").status_code == 204

    as_user(viewer)
    assert on_trail(client, route) == []

    # Others still see it
    as_user(person(session, "stranger"))
    assert on_trail(client, route) == [photo["id"]]
