"""
Finds free photos of what a trail passes. Wikidata has one chosen photo for most
peaks, falls and lakes, with coordinates, so they can be matched to the trail's line.
Searching Wikimedia Commons by name instead finds many photos of other things.
"""

import html
import logging
import re
import time
from typing import Optional
from urllib.parse import unquote

import requests

from app.services.trail_line import TrailLine

logger = logging.getLogger(__name__)

WIKIDATA_URL = "https://query.wikidata.org/sparql"
COMMONS_URL = "https://commons.wikimedia.org/w/api.php"
HEADERS = {"User-Agent": "hiking-trail-importer/1.0"}

MAX_AWAY_M = 200.0
MAX_PHOTOS = 3
# Landforms, bodies of water, trails and hiking trails. Not hotels and visitor centers.
KINDS = "wd:Q271669 wd:Q15324 wd:Q628179 wd:Q2143825"
FREE_LICENSE = re.compile(r"^(CC0|CC BY(-SA)? \d|Public domain)", re.IGNORECASE)
WIDTH = 960  # One of the sizes Wikimedia keeps ready


def _get(url: str, params: dict) -> Optional[dict]:
    """The answer, or None if it failed. Waits once if asked to slow down."""
    try:
        for _ in range(2):
            response = requests.get(url, params=params, headers=HEADERS, timeout=45)
            if response.status_code != 429:
                break
            time.sleep(min(int(response.headers.get("retry-after", 10)), 60))
        response.raise_for_status()
        return response.json()
    except (requests.RequestException, ValueError) as e:
        logger.warning(f"Couldn't look up photos: {e}")
        return None


def _landmarks(line: TrailLine) -> list[dict]:
    lons, lats = zip(*line.points)
    margin = 0.004  # Over 200 m
    query = f"""
    SELECT DISTINCT ?item ?itemLabel ?place ?image ?links WHERE {{
      SERVICE wikibase:box {{
        ?item wdt:P625 ?place.
        bd:serviceParam wikibase:cornerSouthWest
          "Point({min(lons) - margin} {min(lats) - margin})"^^geo:wktLiteral;
          wikibase:cornerNorthEast
          "Point({max(lons) + margin} {max(lats) + margin})"^^geo:wktLiteral.
      }}
      ?item wdt:P18 ?image; wikibase:sitelinks ?links.
      FILTER EXISTS {{ VALUES ?kind {{ {KINDS} }} ?item wdt:P31/wdt:P279* ?kind. }}
      SERVICE wikibase:label {{ bd:serviceParam wikibase:language "en". }}
    }}"""
    data = _get(WIKIDATA_URL, {"query": query, "format": "json"})
    found = []
    for row in data["results"]["bindings"] if data else []:
        place = re.fullmatch(r"Point\((\S+) (\S+)\)", row["place"]["value"])
        if not place:
            continue
        _, away = line.locate(float(place[1]), float(place[2]))
        if away <= MAX_AWAY_M:
            found.append(
                {
                    "name": row["itemLabel"]["value"],
                    "file": unquote(row["image"]["value"].split("FilePath/")[-1]),
                    "links": int(row["links"]["value"]),
                }
            )
    return found


def _credited(files: list[str]) -> dict[str, dict]:
    """The photos that are free to use and wide enough for a header, by file name."""
    data = _get(
        COMMONS_URL,
        {
            "action": "query",
            "format": "json",
            "formatversion": 2,
            "titles": "|".join(f"File:{name}" for name in files),
            "prop": "imageinfo",
            "iiprop": "url|size|mime|extmetadata",
            "iiurlwidth": WIDTH,
            "iiextmetadatafilter": "LicenseShortName|Artist",
        },
    )
    photos = {}
    for page in data["query"]["pages"] if data else []:
        info = page.get("imageinfo", [{}])[0]
        meta = info.get("extmetadata", {})
        text = {
            key: " ".join(
                html.unescape(re.sub(r"<[^>]+>", " ", meta[key]["value"])).split()
            )
            for key in meta
        }
        license_name = text.get("LicenseShortName", "")
        if (
            info.get("mime") == "image/jpeg"
            and info["width"] >= max(1000, 0.95 * info["height"])
            and FREE_LICENSE.match(license_name)
            and text.get("Artist", "self").lower() != "self"
        ):
            photos[page["title"].removeprefix("File:")] = {
                "url": info["thumburl"].split("?")[0],  # Without tracking
                "credit": text["Artist"][:80],
                "license": license_name,
                "source": info["descriptionurl"],
            }
    return photos


def find_photos(name: str, line: TrailLine) -> list[dict]:
    """
    Up to three photos with their credits: first of places the trail is named after,
    then of the best-known ones.
    """
    places = _landmarks(line)
    if not places:
        return []

    def order(place: dict) -> tuple:
        same = place["name"].removeprefix("The ").casefold() in name.casefold()
        return (not same, -place["links"])

    files = list(dict.fromkeys(p["file"] for p in sorted(places, key=order)))[:10]
    photos = _credited(files)
    return [
        {**photos[file], "name": next(p["name"] for p in places if p["file"] == file)}
        for file in files
        if file in photos
    ][:MAX_PHOTOS]
