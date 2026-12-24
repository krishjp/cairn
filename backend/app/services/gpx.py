"""Reads recorded tracks from GPX files. Uploads are untrusted input."""

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Optional
from xml.etree.ElementTree import ParseError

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


class GpxError(ValueError):
    """The file can't be used; the message is shown to the user."""


@dataclass
class GpxTrack:
    name: Optional[str]
    line: LineString
    distance_m: float
    moving_time_s: Optional[int]  # None when the file has no usable timestamps
    start: Optional[datetime]  # Naive UTC, like the rest of the database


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


def parse_gpx(data: bytes) -> GpxTrack:
    try:
        root = fromstring(data, forbid_dtd=True)
    except (ParseError, DefusedXmlException, ValueError, LookupError):
        raise GpxError("This file isn't a readable GPX file.")
    if _local_name(root) != "gpx":
        raise GpxError("This file isn't a readable GPX file.")

    name = None
    segments = []
    for track in root:
        if _local_name(track) != "trk":
            continue
        name = name or _child_text(track, "name")
        for segment in track:
            if _local_name(segment) == "trkseg":
                points = [_parse_point(p) for p in segment if _local_name(p) == "trkpt"]
                if points:
                    segments.append(points)

    distance = moving = elapsed = 0.0
    # The recorder was off between segments, so those gaps don't count.
    for points in segments:
        for (lon1, lat1, t1), (lon2, lat2, t2) in zip(points, points[1:]):
            step = GEOD.inv(lon1, lat1, lon2, lat2)[2]
            distance += step
            seconds = (t2 - t1).total_seconds() if t1 and t2 else 0
            if seconds > 0:
                elapsed += seconds
                if step / seconds >= MIN_MOVING_SPEED_MPS:
                    moving += seconds

    if distance <= 0:
        raise GpxError(
            "This GPX file has no recorded track. "
            "Planned routes and waypoints can't be logged as hikes."
        )

    points = [point for segment in segments for point in segment]
    return GpxTrack(
        name=name[:200] if name else None,
        line=simplify_geometry(LineString([(lon, lat) for lon, lat, _ in points])),
        distance_m=round(distance, 1),
        moving_time_s=round(moving or elapsed) or None,
        start=next((time for _, _, time in points if time), None),
    )
