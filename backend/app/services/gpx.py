"""Reads recorded tracks from GPX files. Uploads are untrusted input."""

from dataclasses import dataclass
from datetime import datetime, timezone
from statistics import median
from typing import Optional
from xml.etree.ElementTree import ParseError
from xml.sax.saxutils import escape

import numpy as np
import pyproj
from defusedxml import DefusedXmlException
from defusedxml.ElementTree import fromstring
from shapely.geometry import LineString

from app.services.geometry import simplify_geometry

GEOD = pyproj.Geod(ellps="WGS84")
# Slower than this between two points counts as standing still.
MIN_MOVING_SPEED_MPS = 1 / 3.6  # 1 km/h
# Web Mercator, used for matching, ends here.
MAX_LATITUDE = 85.0
# No hike comes near these. Lines that do are costly to measure and match.
MAX_POINTS = 100_000
MAX_STEP_M = 50_000.0
# Further than this between two segments, a shuttle ride included, isn't one hike
MAX_GAP_M = 200_000.0
# Closer than this, the two sides of a pause are one stretch of path
MIN_BREAK_M = 50.0
MAX_TOTAL_M = 1_000_000.0
# Some apps, Strava included, write one segment whatever happened. A wait this long,
# and this many times the usual one, means the recording stopped.
MIN_STOP_S = 60.0
STOP_TIMES_USUAL = 10
# Positions further apart than this, faster than any car, are GPS finding itself again
MIN_LEAP_M = 100.0
LEAP_SPEED_MPS = 40.0
# One position this far off, reached and left faster than anyone hikes, is a GPS error
MIN_SPIKE_M = 30.0
SPIKE_SPEED_MPS = 8.0
# Smaller moves are mostly GPS wandering, which adds up. The phone recorder skips them too
MIN_STEP_M = 5.0
# The line of an Ometto recording keeps finer detail than that. Its phone's GPS is steady
# enough to draw, while distance and time are still measured in the longer steps.
RECORDED_STEP_M = 2.0


class GpxError(ValueError):
    """The file can't be used; the message is shown to the user."""


@dataclass
class GpxTrack:
    name: Optional[str]
    line: LineString
    distance_m: float
    moving_time_s: Optional[int]  # None when the file has no usable timestamps
    start: Optional[datetime]  # Naive UTC, like the rest of the database
    # Vertices of `line` reached by a gap, not by the hiker: see _join
    breaks: list[int]
    # Seconds of moving time up to each vertex of `line`. None without timestamps
    times: Optional[list[int]] = None
    elapsed_time_s: Optional[int] = None  # First point to last, rests included


def _local_name(element) -> str:
    """Tag without its namespace, which differs between GPX 1.0 and 1.1."""
    return element.tag.rsplit("}", 1)[-1] if isinstance(element.tag, str) else ""


def _child_text(element, name: str) -> Optional[str]:
    for child in element:
        if _local_name(child) == name:
            return (child.text or "").strip() or None
    return None


def _parse_time(value: Optional[str]) -> Optional[datetime]:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            return parsed
        return parsed.astimezone(timezone.utc).replace(tzinfo=None)
    except (ValueError, OverflowError):
        return None


def _parse_point(element) -> tuple[float, float, Optional[datetime]]:
    try:
        lat, lon = float(element.get("lat", "")), float(element.get("lon", ""))
    except ValueError:
        raise GpxError("This GPX file has a point without a valid position.")
    # Written so that NaN fails too
    if not (-MAX_LATITUDE <= lat <= MAX_LATITUDE and -180 <= lon <= 180):
        raise GpxError("This GPX file has a point without a valid position.")
    return lon, lat, _parse_time(_child_text(element, "time"))


def _steps(points: list) -> list[float]:
    """Metres from each point to the next."""
    if len(points) < 2:
        return []
    lons = [p[0] for p in points]
    lats = [p[1] for p in points]
    return GEOD.inv(lons[:-1], lats[:-1], lons[1:], lats[1:])[2]


def _check_size(segments: list, points: list) -> None:
    """
    A jump within a segment is refused, and so is a far bigger one between two. The
    total includes the gaps, so that many of them can't add up to anything.
    """
    jumped = any(step > MAX_STEP_M for s in segments for step in _steps(s))
    gaps = (_steps([a[-1], b[0]])[0] for a, b in zip(segments, segments[1:]))
    if jumped or any(gap > MAX_GAP_M for gap in gaps):
        limit = MAX_STEP_M if jumped else MAX_GAP_M
        raise GpxError(
            f"This GPX file jumps more than {limit / 1000:.0f} km between two "
            "points, so it can't be a single hike."
        )
    if sum(_steps(points)) > MAX_TOTAL_M:
        raise GpxError(
            f"This GPX track is longer than {MAX_TOTAL_M / 1000:,.0f} km, "
            "so it can't be a single hike."
        )


def _split_at_gaps(points: list) -> list[list]:
    """A segment, divided where the recording stopped and went on somewhere else."""
    waits = [
        (b[2] - a[2]).total_seconds() if a[2] and b[2] else 0.0
        for a, b in zip(points, points[1:])
    ]
    timed = [wait for wait in waits if wait > 0]
    if not timed:
        return [points]
    # Some trackers only save a point every few minutes, so compare with the usual wait
    stop = max(MIN_STOP_S, STOP_TIMES_USUAL * median(timed))
    parts, first = [], 0
    for i, (step, wait) in enumerate(zip(_steps(points), waits), start=1):
        stopped = wait > stop and step > MIN_BREAK_M
        leapt = wait > 0 and step > MIN_LEAP_M and step / wait > LEAP_SPEED_MPS
        if stopped or leapt:
            parts.append(points[first:i])
            first = i
    return [*parts, points[first:]]


def _seconds(a: tuple, b: tuple) -> float:
    """From one point to the next, or 0 if that isn't known."""
    return max((b[2] - a[2]).total_seconds(), 0.0) if a[2] and b[2] else 0.0


def _without_spikes(points: list) -> list:
    """Leaves out single positions that jump far away and back."""
    steps = _steps(points)

    def is_fast(i: int) -> bool:
        """The step from point i, which has to be long as well."""
        seconds = _seconds(points[i], points[i + 1])
        return steps[i] > MIN_SPIKE_M and steps[i] > SPIKE_SPEED_MPS * seconds > 0

    def is_spike(i: int) -> bool:
        if not (is_fast(i - 1) and is_fast(i)):
            return False
        past_it = _steps([points[i - 1], points[i + 1]])[0]
        return past_it < (steps[i - 1] + steps[i]) / 4

    last = len(points) - 1
    return [p for i, p in enumerate(points) if i in (0, last) or not is_spike(i)]


def _without_wandering(points: list, min_step: float = MIN_STEP_M) -> list:
    """
    Leaves out points less than a step from the one before, but for the last one, and
    the one where a rest ends. A track without times stays as it is, since only its
    exact line tells whether it is new.
    """
    if not any(time for _, _, time in points):
        return points
    kept = points[:1]
    steps = _steps(points)
    away = 0.0  # From the last point kept to the one before this
    for i in range(1, len(points)):
        before, point = points[i - 1], points[i]
        step = steps[i - 1] if kept[-1] is before else _steps([kept[-1], point])[0]
        if step < min_step and i < len(points) - 1:
            away = step
            continue
        if kept[-1] is not before:
            if away < MIN_MOVING_SPEED_MPS * _seconds(kept[-1], before):
                kept.append(before)
        kept.append(point)
    return kept


def _join(segments: list) -> tuple[LineString, list[int], list[int]]:
    """
    One line for the database, where it crosses ground that wasn't recorded, and
    which point each of its vertices was. Segments are simplified one at a time, so
    the ends of each gap are kept.
    """
    coords, breaks, count = [], [], 0
    for segment in segments:
        # The point's number goes along as the height, which simplifying ignores
        part = [(lon, lat, count + i) for i, (lon, lat, _) in enumerate(segment)]
        count += len(segment)
        if len(part) > 1:
            part = list(simplify_geometry(LineString(part)).coords)
        if coords and _steps([coords[-1], part[0]])[0] > MIN_BREAK_M:
            breaks.append(len(coords))
        coords.extend(part)
    line = LineString([(lon, lat) for lon, lat, _ in coords])
    return line, breaks, [int(number) for _, _, number in coords]


def parse_gpx(data: bytes, step_m: float = MIN_STEP_M) -> GpxTrack:
    root = _read(data)

    name = None
    segments = []
    count = 0
    for track in root:
        if _local_name(track) != "trk":
            continue
        name = name or _child_text(track, "name")
        for segment in track:
            if _local_name(segment) == "trkseg":
                elements = [p for p in segment if _local_name(p) == "trkpt"]
                count += len(elements)
                if count > MAX_POINTS:
                    raise GpxError(
                        f"This GPX file has more than {MAX_POINTS:,} points. "
                        "Simplify it or split it into several hikes."
                    )
                points = [_parse_point(p) for p in elements]
                if points:
                    segments.append(points)

    points = [point for segment in segments for point in segment]
    _check_size(segments, points)
    return make_track(segments, name, step_m)


def parse_planned(data: bytes) -> tuple[Optional[str], list]:
    """
    The name and line of a route to follow: its tracks, or else its planned routes,
    as (longitude, latitude) points. Times are not needed. Untrusted like any upload.
    """
    root = _read(data)
    for kind, holder, point in (("trk", "trkseg", "trkpt"), ("rte", "rte", "rtept")):
        name, segments, count = None, [], 0
        for route in root:
            if _local_name(route) != kind:
                continue
            name = name or _child_text(route, "name")
            for segment in [route] if kind == holder else route:
                if _local_name(segment) != holder:
                    continue
                elements = [p for p in segment if _local_name(p) == point]
                count += len(elements)
                if count > MAX_POINTS:
                    raise GpxError(
                        f"This GPX file has more than {MAX_POINTS:,} points."
                    )
                if elements:
                    segments.append([_parse_point(p) for p in elements])
        points = [(lon, lat) for segment in segments for lon, lat, _ in segment]
        if len(set(points)) > 1:
            _check_size(segments, [p for segment in segments for p in segment])
            return name[:200] if name else None, points
    raise GpxError("This GPX file has no route or track to follow.")


def _read(data: bytes):
    """The file's root element."""
    try:
        root = fromstring(data, forbid_dtd=True)
    except (ParseError, DefusedXmlException, ValueError, LookupError):
        raise GpxError("This file isn't a readable GPX file.")
    if _local_name(root) != "gpx":
        raise GpxError("This file isn't a readable GPX file.")
    return root


def write_gpx(name: str, line: list, places: list = (), source: str = "") -> str:
    """A route as GPX 1.1, from (longitude, latitude) points and named places."""
    lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<gpx version="1.1" creator="Ometto" xmlns="http://www.topografix.com/GPX/1/1">',
        "  <metadata>",
        f"    <name>{_text(name)}</name>",
    ]
    if source:
        lines.append(f"    <desc>{_text(source)}</desc>")
    lines.append("  </metadata>")
    for lon, lat, place, kind in places:
        lines.append(
            f'  <wpt lat="{lat:.6f}" lon="{lon:.6f}">'
            f"<name>{_text(place)}</name><type>{_text(kind)}</type></wpt>"
        )
    lines += ["  <trk>", f"    <name>{_text(name)}</name>", "    <trkseg>"]
    lines += [f'      <trkpt lat="{p[1]:.6f}" lon="{p[0]:.6f}"/>' for p in line]
    lines += ["    </trkseg>", "  </trk>", "</gpx>", ""]
    return "\n".join(lines)


def _text(value: str) -> str:
    """For between XML tags. Characters that XML can't hold are left out."""
    return escape("".join(c for c in value if c >= " " or c in "\t\n"))


def _times_at(points: list, measured: list, moved: list) -> list:
    """Moving time at each point, from the times at the ones measured."""
    if points == measured:
        return moved
    known = [(time.timestamp(), m) for (_, _, time), m in zip(measured, moved) if time]
    if not known:
        return [moved[0]] * len(points)
    at, value = zip(*known)
    return [
        float(np.interp(time.timestamp(), at, value)) if time else moved[0]
        for _, _, time in points
    ]


def make_track(
    segments: list[list], name: Optional[str] = None, step_m: float = MIN_STEP_M
) -> GpxTrack:
    """From (longitude, latitude, time) points, one list for each stretch recorded."""
    clock = [time for s in segments for _, _, time in s if time]
    start = clock[0] if clock else None
    elapsed_time = round((max(clock) - min(clock)).total_seconds()) if clock else 0
    parts = [
        part
        for segment in segments
        for part in _split_at_gaps(_without_spikes(segment))
    ]
    segments = [_without_wandering(part, step_m) for part in parts]
    distance = moving = elapsed = 0.0
    moved = []  # Moving time up to each point
    # The recorder was off between segments, so those gaps don't count.
    for part, kept in zip(parts, segments):
        measured = _without_wandering(part)
        so_far = [moving]
        for a, b, step in zip(measured, measured[1:], _steps(measured)):
            distance += step
            seconds = _seconds(a, b)
            elapsed += seconds
            if seconds and step / seconds >= MIN_MOVING_SPEED_MPS:
                moving += seconds
            so_far.append(moving)
        moved += _times_at(kept, measured, so_far)

    if distance <= 0:
        raise GpxError(
            "This GPX file has no recorded track. "
            "Planned routes and waypoints can't be logged as hikes."
        )
    line, breaks, numbers = _join(segments)
    return GpxTrack(
        name=name[:200] if name else None,
        line=line,
        breaks=breaks,
        times=[round(moved[i]) for i in numbers] if moving else None,
        distance_m=round(distance, 1),
        moving_time_s=round(moving or elapsed) or None,
        start=start,
        elapsed_time_s=elapsed_time or None,
    )
