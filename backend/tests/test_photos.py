"""Photos for trails: only free ones, with a credit, of places the trail passes."""

from app.services import photos
from app.services.trail_line import TrailLine

LINE = TrailLine([(-119.56, 37.73), (-119.55, 37.73)])


def landmark(name, lon, links):
    return {
        "itemLabel": {"value": name},
        "place": {"value": f"Point({lon} 37.7305)"},
        "image": {"value": f"http://x/Special:FilePath/{name}%201.jpg"},
        "links": {"value": str(links)},
    }


def page(name, license_name="CC BY-SA 4.0", artist="<a>Ann</a>", **size):
    return {
        "title": f"File:{name} 1.jpg",
        "imageinfo": [
            {
                "mime": "image/jpeg",
                "width": 2000,
                "height": 1500,
                **size,
                "thumburl": f"http://x/{name}.jpg?utm=1",
                "descriptionurl": f"http://x/File:{name}",
                "extmetadata": {
                    "LicenseShortName": {"value": license_name},
                    "Artist": {"value": artist},
                },
            }
        ],
    }


def answer(monkeypatch, landmarks, pages):
    def get(url, params):
        if url == photos.WIKIDATA_URL:
            return {"results": {"bindings": landmarks}}
        return {"query": {"pages": pages}}

    monkeypatch.setattr(photos, "_get", get)


def test_named_landmark_comes_first_and_far_ones_are_left_out(monkeypatch):
    answer(
        monkeypatch,
        [
            landmark("Famous", -119.555, 40),
            landmark("Gem", -119.556, 2),
            landmark("Far", -119.50, 90),
        ],
        [page("Famous"), page("Gem"), page("Far")],
    )
    found = photos.find_photos("Gem Lake Trail", LINE)
    assert [p["name"] for p in found] == ["Gem", "Famous"]
    assert found[0]["credit"] == "Ann"
    assert found[0]["url"] == "http://x/Gem.jpg"


def test_photos_that_cannot_be_credited_or_cropped_are_left_out(monkeypatch):
    names = ["Unfree", "Nameless", "Tall", "Small"]
    answer(
        monkeypatch,
        [landmark(name, -119.555, 1) for name in names],
        [
            page("Unfree", license_name="GFDL 1.2"),
            page("Nameless", artist="self"),
            page("Tall", height=3000),
            page("Small", width=600, height=400),
        ],
    )
    assert photos.find_photos("Trail", LINE) == []


def test_failed_lookup_finds_nothing(monkeypatch):
    monkeypatch.setattr(photos, "_get", lambda url, params: None)
    assert photos.find_photos("Trail", LINE) == []
