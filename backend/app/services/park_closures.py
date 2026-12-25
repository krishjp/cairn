"""
Trail closures as national parks publish them in the National Park Service's public map
data, which needs no key. Only for app.check_closures: nobody waits for these answers.

What was found on December 25, 2026:

- Yosemite draws the closed stretches themselves, with the day each closure starts, and
  describes them in alerts. It agreed with the park's conditions page, and closures that
  were over were gone. Used.
- Great Smoky Mountains marks whole pieces of its trails as closed, without dates, and
  often with a note. The closed trails were those on the park's closures page. A note can
  say that only a part of a piece is closed, and can be old, so notes go to the admin.
  Used, but not its cautions, which are mostly for people on horses.
- Rocky Mountain has a layer of closed trails too (ROMO_LAW_Trails_closures_ln_view). It
  has no dates or reasons, hadn't changed for nine months, and had one closure that the
  park's own trail report didn't mention. Not used.
"""

from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from typing import Any, Callable, Optional
from zoneinfo import ZoneInfo

import requests

from app.services.official import same_name
from app.services.trail_line import TrailLine

SERVICES = "https://services1.arcgis.com/fBc8EJBxQRMcHlei/arcgis/rest/services"
HEADERS = {"User-Agent": "trail-closure-check/1.0"}
# How far an alert's pin may be from the closed trail it is about
ALERT_AWAY_M = 2000.0

STRING, DATE = "esriFieldTypeString", "esriFieldTypeDate"
LINES, POINTS = "esriGeometryPolyline", "esriGeometryPoint"


class SourceError(Exception):
    """The park's data couldn't be read, or isn't what it was. Says what is wrong."""


@dataclass
class Closure:
    name: str
    # Lines of [longitude, latitude] points
    paths: list[list]
    # What the park says about it, which can be nothing
    words: str
    source_url: str
    start_on: Optional[date] = None
    end_on: Optional[date] = None


@dataclass(frozen=True)
class Source:
    name: str
    time_zone: ZoneInfo
    fetch: Callable[["Source"], list[Closure]]
    # Whether the lines are only as long as what is closed, not whole pieces of trail
    is_exact: bool


def now() -> datetime:
    return datetime.now(timezone.utc)


def _get(url: str, params: dict) -> dict:
    try:
        response = requests.get(url, params=params, headers=HEADERS, timeout=30)
        response.raise_for_status()
        data = response.json()
    except (requests.RequestException, ValueError) as e:
        raise SourceError(f"no usable answer ({type(e).__name__})")
    # Errors come with status 200
    if not isinstance(data, dict) or "error" in data:
        raise SourceError("the service answered with an error")
    return data


def _query(layer: str, shape: str, fields: dict[str, str], where: str) -> list[dict]:
    """
    Everything that matches in a layer, or a SourceError if the layer isn't as expected:
    a closure that can't be read must not look like one that is over.
    """
    url = f"{SERVICES}/{layer}"
    data = _get(
        f"{url}/query",
        {"where": where, "outFields": ",".join(fields), "outSR": 4326, "f": "json"},
    )
    features = data.get("features")
    if not isinstance(features, list) or data.get("exceededTransferLimit"):
        raise SourceError("the answer is incomplete")
    # An answer without features doesn't describe them, but the layer does
    about = data if features else _get(url, {"f": "json"})
    types = {f.get("name"): f.get("type") for f in about.get("fields") or []}
    if about.get("geometryType") != shape or not fields.items() <= types.items():
        raise SourceError("its format has changed")
    return features


def _paths(feature: dict) -> list[list]:
    paths = (feature.get("geometry") or {}).get("paths")
    if not paths or any(len(path) < 2 for path in paths):
        raise SourceError("a closure has no line")
    return paths


def _day(moment: Optional[int], zone: ZoneInfo) -> Optional[date]:
    """The day it was in the park at a time given in milliseconds."""
    if moment is None:
        return None
    start = datetime(1970, 1, 1, tzinfo=timezone.utc)
    return (start + timedelta(milliseconds=moment)).astimezone(zone).date()


def _last_day(moment: Optional[int], zone: ZoneInfo) -> Optional[date]:
    """One that ends at midnight was last in force the day before."""
    return None if moment is None else _day(moment - 1, zone)


def _text(value: Any) -> str:
    return " ".join(str(value or "").split())


def _nps_page(url: Optional[str], otherwise: str) -> str:
    return url if (url or "").startswith("https://www.nps.gov/") else otherwise


def _is_about(alert: dict, name: str, paths: list[list]) -> bool:
    title = f" {same_name(_text(alert['attributes']['alert']))} "
    at = alert.get("geometry")
    return bool(
        name
        and at
        and f" {same_name(name)} " in title
        and min(TrailLine(p).locate(at["x"], at["y"])[1] for p in paths) <= ALERT_AWAY_M
    )


def fetch_yosemite(source: Source) -> list[Closure]:
    layer = "YOSE_Closures_public/FeatureServer"
    dates = {"starttime": DATE, "endtime": DATE}
    lines = _query(f"{layer}/12", LINES, {"trail": STRING, **dates}, "1=1")
    alerts = _query(
        f"{layer}/11",
        POINTS,
        {"alert": STRING, "description": STRING, "url": STRING, **dates},
        "1=1",
    )
    zone = source.time_zone
    today = now().astimezone(zone).date()

    def is_over(feature: dict) -> bool:
        last = _last_day(feature["attributes"]["endtime"], zone)
        return last is not None and last < today

    by_name = defaultdict(list)
    for line in lines:
        if not is_over(line):
            by_name[_text(line["attributes"]["trail"])].append(line)
    alerts = [a for a in alerts if not is_over(a)]
    closures = []
    for name, pieces in by_name.items():
        paths = [path for piece in pieces for path in _paths(piece)]
        about = [a["attributes"] for a in alerts if _is_about(a, name, paths)]
        starts, ends = (
            [day(piece["attributes"][field], zone) for piece in pieces]
            for day, field in ((_day, "starttime"), (_last_day, "endtime"))
        )
        closures.append(
            Closure(
                name=name,
                paths=paths,
                words=" ".join(sorted({_text(a["description"]) for a in about})),
                source_url=_nps_page(
                    next((a["url"] for a in about), None),
                    "https://www.nps.gov/yose/planyourvisit/conditions.htm",
                ),
                # One without a day has no known start or end, nor do they together
                start_on=None if None in starts else min(starts),
                end_on=None if None in ends else max(ends),
            )
        )
    return closures


SMOKIES_CLOSED = {"Closed", "Closed (Bears)", "Closed For Season"}
SMOKIES_NOT_CLOSED = {"Open", "Caution", "Warning (Bears)"}


def fetch_smokies(source: Source) -> list[Closure]:
    pieces = _query(
        "GRSM_TRAILS/FeatureServer/0",
        LINES,
        {"TRAILNAME": STRING, "ACCESS": STRING, "NOTES": STRING},
        "ACCESS <> 'Open'",
    )
    by_name = defaultdict(list)
    for piece in pieces:
        access = piece["attributes"]["ACCESS"]
        if access in SMOKIES_CLOSED:
            by_name[_text(piece["attributes"]["TRAILNAME"])].append(piece)
        elif access not in SMOKIES_NOT_CLOSED:
            raise SourceError("its format has changed")
    return [
        Closure(
            name=name,
            paths=[path for piece in closed for path in _paths(piece)],
            words=" ".join(
                sorted({_text(p["attributes"]["NOTES"]) for p in closed} - {""})
            ),
            source_url="https://www.nps.gov/grsm/planyourvisit/temproadclose.htm",
        )
        for name, closed in by_name.items()
    ]


SOURCES = [
    Source("Yosemite", ZoneInfo("America/Los_Angeles"), fetch_yosemite, True),
    Source("Great Smoky Mountains", ZoneInfo("America/New_York"), fetch_smokies, False),
]


def read_source(source: Source) -> list[Closure]:
    try:
        return source.fetch(source)
    except (AttributeError, KeyError, TypeError, ValueError, OverflowError) as e:
        raise SourceError(f"its format has changed ({type(e).__name__})")
