"""How much a trail climbs, from the heights the USGS has along its line."""

import hashlib
import json
import time
from typing import Optional

import numpy as np
import requests
from sqlmodel import Session

from app.models.models import CanonicalRoute, TrailElevation
from app.services.trail_line import TrailLine

# The 3D Elevation Program, in the public domain. No key needed.
SERVICE_URL = (
    "https://elevation.nationalmap.gov/arcgis/rest/services/"
    "3DEPElevation/ImageServer/getSamples"
)
HEADERS = {"User-Agent": "OmettoApp/1.0"}
POINTS_PER_REQUEST = 500
TIMEOUT_SECONDS = 90
RETRY_WAITS_S = (5, 20, 60)
PAUSE_S = 1.0

# With these, half of 13 trails came within 5% of the climb their park publishes, and
# the worst 23% off. Without smoothing, bumps in the data count as climbing.
STEP_M = 30.0
SMOOTH_POINTS = 5
MIN_CHANGE_M = 2.0
# Raise this when the numbers above change, so every trail is worked out again
RECIPE = 1
# The app shows trails with a longer way back one way: MAX_RETURN_M in lib/sections.ts
MAX_RETURN_M = 10 * 1609.34
# Heights sent for a trail page's chart
CHART_POINTS = 160


class ServiceDown(Exception):
    """The USGS didn't answer properly. Trying again later may work."""


class NoCoverage(Exception):
    """The USGS has no heights for some of the line, as outside the US."""


def line_key(line: TrailLine) -> str:
    """Differs when the trail's line does, or how heights are worked out."""
    return f"{RECIPE}:{hashlib.sha256(line.points.tobytes()).hexdigest()}"


def _positions(length_m: float) -> np.ndarray:
    return np.append(np.arange(0, length_m, STEP_M), length_m)


def _ask(points: list) -> list[float]:
    spatial = {"wkid": 4326}
    form = {
        "f": "json",
        "geometryType": "esriGeometryMultipoint",
        "geometry": json.dumps({"points": points, "spatialReference": spatial}),
        "returnFirstValueOnly": "true",
        "interpolation": "RSP_BilinearInterpolation",
        "pixelSize": json.dumps(
            {"x": STEP_M, "y": STEP_M, "spatialReference": {"wkid": 3857}}
        ),
    }
    try:
        response = requests.post(
            SERVICE_URL, data=form, headers=HEADERS, timeout=TIMEOUT_SECONDS
        )
        response.raise_for_status()
        answer = response.json()
        # What it says when it has none of the points
        if answer.get("error", {}).get("code") == 400:
            raise NoCoverage
        if "samples" not in answer:
            raise ValueError(f"unexpected answer: {str(answer)[:200]}")
        # In no particular order, and without the points it has nothing for
        heights = {s["locationId"]: s["value"] for s in answer["samples"]}
    except (requests.RequestException, ValueError, KeyError, AttributeError) as e:
        raise ServiceDown(str(e)) from e
    try:
        found = [float(heights[i]) for i in range(len(points))]
    except (KeyError, ValueError, TypeError) as e:
        raise NoCoverage from e
    if not all(-500 < height < 9000 for height in found):  # Also false for NaN
        raise NoCoverage
    return found


def sample_points(line: TrailLine) -> list[tuple[float, float]]:
    """Where along the line heights are wanted."""
    return [line.point_at(at) for at in _positions(line.length)]


def fetch_heights(line: TrailLine) -> list[float]:
    """Heights along the line. Takes up to minutes, so never while someone waits."""
    points = sample_points(line)
    heights = []
    for first in range(0, len(points), POINTS_PER_REQUEST):
        for wait in (*RETRY_WAITS_S, None):
            time.sleep(PAUSE_S)
            try:
                heights += _ask(points[first : first + POINTS_PER_REQUEST])
                break
            except ServiceDown:
                if wait is None:
                    raise
                time.sleep(wait)
    return heights


def smooth(heights: list[float]) -> list[float]:
    half = SMOOTH_POINTS // 2
    return [
        float(np.mean(heights[max(0, i - half) : i + half + 1]))
        for i in range(len(heights))
    ]


def climb(profile) -> tuple[float, float]:
    """Metres up and down, leaving out changes too small to be sure of."""
    up = down = 0.0
    last = profile[0]
    for height in profile:
        change = height - last
        if abs(change) > MIN_CHANGE_M:
            up += max(change, 0)
            down += max(-change, 0)
            last = height
    return up, down


def elevation_from(line: TrailLine, heights: list[float]) -> dict:
    """The fields of a TrailElevation, but for its trail."""
    profile = [round(height, 1) for height in smooth(heights)]
    up, down = climb(profile)
    return {
        "up_m": up,
        "down_m": down,
        "low_m": min(profile),
        "high_m": max(profile),
        "profile": profile,
        "line_key": line_key(line),
    }


def turned_elevation(stored: TrailElevation, old: TrailLine, new: TrailLine) -> dict:
    """
    The fields that change when a trail's line is reversed. None do if the heights are
    for another line than `old`, so that they are fetched again.
    """
    if stored.line_key != line_key(old):
        return {}
    # The last step is shorter than the rest, so the heights are between the old ones
    from_old_start = old.length - _positions(new.length)
    heights = np.interp(from_old_start, _positions(old.length), stored.profile)
    return {
        "up_m": stored.down_m,
        "down_m": stored.up_m,
        "profile": [round(float(height), 1) for height in heights],
        "line_key": line_key(new),
    }


def elevation_of(
    route: CanonicalRoute, parent: Optional[CanonicalRoute], session: Session
) -> Optional[dict]:
    """
    What a trail's page shows, or None without heights for its line as it is now. A
    section's comes from its trail's profile. Only reads what is stored.
    `round_trip_up_m` is all the climbing on a path to a loop: there, around and back.
    """
    trail = parent or route
    stored = session.get(TrailElevation, trail.id)
    if not stored:
        return None
    line = TrailLine.of(trail.geometry, name=trail.name)
    if stored.line_key != line_key(line):
        return None

    def between(start_m: float, end_m: float) -> list[float]:
        positions = _positions(line.length)
        start, end = np.interp([start_m, end_m], positions, stored.profile)
        inside = (positions > start_m) & (positions < end_m)
        return [start, *np.asarray(stored.profile)[inside], end]

    if not parent:
        fields = stored.model_dump(include={"up_m", "down_m", "low_m", "high_m"})
        if line.inner_loop:
            start_m, end_m = line.inner_loop
            around, _ = climb(between(start_m, end_m))
            there_and_back = sum(
                sum(climb(between(*path)))
                for path in ((0.0, start_m), (end_m, line.length))
                if path[1] > path[0]
            )
            fields["round_trip_up_m"] = float(there_and_back + around)
        return fields

    part = between(route.start_m, route.end_m)
    up, down = climb(part)
    return {
        "up_m": float(up),
        "down_m": float(down),
        "low_m": float(min(part)),
        "high_m": float(max(part)),
    }


def _is_walked_back(line: TrailLine) -> bool:
    """Whether the app shows a path with a loop there and back: see howHiked there."""
    start_m, end_m = line.inner_loop
    return line.length - (end_m - start_m) <= MAX_RETURN_M


def elevation_profile(
    route: CanonicalRoute, parent: Optional[CanonicalRoute], session: Session
) -> Optional[tuple[list[float], list[float]]]:
    """
    Heights in metres at even distances along a trail or section, for a chart, and how
    far along its line each one is, to show it on a map. A path to a loop goes as it is
    walked: there, around and back. Anything else goes once along its line. None
    wherever `elevation_of` is.
    """
    trail = parent or route
    stored = session.get(TrailElevation, trail.id)
    if not stored:
        return None
    line = TrailLine.of(trail.geometry, name=trail.name)
    if stored.line_key != line_key(line):
        return None

    # Stretches of the line in the order walked, each as (from, to)
    if parent:
        walk = [(route.start_m, route.end_m)]
    elif line.inner_loop and _is_walked_back(line):
        start_m, end_m = line.inner_loop
        if start_m > 0:
            past = [(end_m, line.length), (line.length, end_m)]
            past = past if end_m < line.length else []
            walk = [(0.0, start_m), (start_m, end_m), *past, (start_m, 0.0)]
        else:
            walk = [(line.length, end_m), (start_m, end_m), (end_m, line.length)]
    else:
        walk = [(0.0, line.length)]
    lengths = [abs(end - start) for start, end in walk]
    walked = np.linspace(0, sum(lengths), CHART_POINTS)
    ends = np.cumsum([0, *lengths])
    on_line = np.interp(
        walked,
        np.ravel([(ends[i], ends[i + 1]) for i in range(len(walk))]),
        np.ravel(walk),
    )
    heights = np.interp(on_line, _positions(line.length), stored.profile)
    from_m = route.start_m if parent else 0.0
    return (
        [round(float(height), 1) for height in heights],
        [round(float(at - from_m), 1) for at in on_line],
    )
