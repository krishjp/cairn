"""Works out which trail, or part of a trail, a recorded hike followed."""

import logging
from dataclasses import dataclass
from typing import Optional, Tuple

import numpy as np
import shapely
from shapely.geometry import LineString
from sqlalchemy import func
from sqlalchemy.dialects.postgresql import insert
from sqlmodel import Session, select

from app.core.config import settings
from app.core.db import engine
from app.models.models import Activity, CanonicalRoute, SectionSuggestion
from app.services.sections import (
    MIN_SECTION_M,
    covers_whole,
    default_name,
    end_tolerance,
    find_section,
    line_facts,
    trail_length,
    whole_tolerance,
)
from app.services.trail_line import METERS_PER_DEGREE, TrailLine

logger = logging.getLogger(__name__)

# Lines are compared by checking points this far apart, or further for huge hikes.
SAMPLE_STEP_M = 10.0
MAX_SAMPLES = 20_000
# A stretch the hike left the trail for, or lost GPS on, doesn't split the hike in
# two if it is shorter than this, or than this share of the hike.
MAX_BREAK_M = 500.0
MAX_BREAK_SHARE = 0.1
# A hike that covers a whole trail and goes on elsewhere, or returns another way, is
# offered that trail if at least this much of the hike is on it.
MOST_OF_HIKE = 0.5
# Between two points of a recording that are both on a trail and at least this far apart,
# the hiker followed the trail, unless that is so many times further than straight on.
MIN_APART_M = 50.0
MAX_DETOUR = 4.0
# Faster than 25 km/h for two minutes is a drive, with its slower parts at over 60% of
# that. Between two drives, a slow stretch shorter than this is traffic.
DRIVE_MPS = 25 / 3.6
DRIVE_S = 120
MAX_TRAFFIC_M = 1000.0


@dataclass
class Fit:
    """How a hike and a trail overlap."""

    on_trail: float  # Share of the hike that is on the trail
    start_m: float  # The part of the trail that was hiked
    end_m: float
    covered_m: float  # How much of that part was really hiked
    wraps: bool = False  # Hiked past the point where a loop starts and ends

    @property
    def is_solid(self) -> bool:
        return self.is_hiked and self.on_trail >= settings.MATCH_OVERLAP_THRESHOLD

    @property
    def is_hiked(self) -> bool:
        """Whether that part of the trail was really hiked, whatever else was."""
        hiked = self.end_m - self.start_m
        return hiked > 0 and self.covered_m >= settings.MATCH_OVERLAP_THRESHOLD * hiked


class _Local:
    """Flat metres around a hike. Accurate enough for distances of a few metres."""

    def __init__(self, line: TrailLine):
        self.origin = (line.points.min(axis=0) + line.points.max(axis=0)) / 2
        self.scale = METERS_PER_DEGREE * np.array(
            [np.cos(np.radians(self.origin[1])), 1.0]
        )

    def __call__(self, points):
        return (points - self.origin) * self.scale


def _samples(line: TrailLine, segments, flat, step: float):
    """Points along the given segments: flat position, position on the line, weight."""
    counts = np.maximum(np.ceil(line.steps[segments] / step), 1).astype(int)
    segment = np.repeat(segments, counts)
    first = np.repeat(np.cumsum(counts) - counts, counts)
    fraction = (np.arange(counts.sum()) - first + 0.5) / np.repeat(counts, counts)
    points = flat[segment] + (flat[segment + 1] - flat[segment]) * fraction[:, None]
    position = line.at[segment] + line.steps[segment] * fraction
    return points, position, line.steps[segment] / np.repeat(counts, counts)


def _tree(segments_from, segments_to) -> shapely.STRtree:
    lines = np.stack([segments_from, segments_to], axis=1)
    return shapely.STRtree(shapely.linestrings(lines))


def _near(points, segments: shapely.STRtree, buffer_m: float):
    """Which points are within the buffer of any of the segments."""
    near = np.zeros(len(points), dtype=bool)
    near[segments.query(points, "dwithin", buffer_m)[0]] = True
    return near


def _segments_near(low, high, trail: TrailLine, trail_flat, buffer_m: float):
    """The trail's segments that are near the box around a hike."""
    a, b = trail_flat[:-1], trail_flat[1:]
    return np.flatnonzero(
        (
            (np.maximum(a, b) >= low - buffer_m) & (np.minimum(a, b) <= high + buffer_m)
        ).all(axis=1)
        & (trail.steps > 0)
    )


def near_line(points, line: TrailLine, buffer_m: float):
    """Which (lon, lat) points are within the buffer of the line."""
    local = _Local(line)
    flat = local(line.points)
    return _near(shapely.points(local(points)), _tree(flat[:-1], flat[1:]), buffer_m)


def measure_on_trail(
    activity: Activity, route: CanonicalRoute
) -> tuple[float, Optional[int]]:
    """
    Metres and moving seconds of a recording that were on a trail, both ways if it
    was walked both ways. No seconds if the recording has no times.
    """
    line, trail = hike_line(activity), TrailLine.of(route.geometry)
    buffer_m = settings.MATCH_BUFFER_METERS
    if line.length == 0:
        return 0.0, None
    hike = _Hike(line)
    trail_flat = hike.local(trail.points)
    nearby = hike.near(trail, trail_flat, buffer_m)
    if not len(nearby):
        return 0.0, None
    position, weight = hike.position, hike.weight
    on = _near(hike.points, _tree(trail_flat[nearby], trail_flat[nearby + 1]), buffer_m)
    followed, _, _ = _between_points(line, trail, hike.local, nearby, position[~on])
    on |= _within(position, followed)
    metres = round(float(weight[on].sum()), 1)
    if not activity.track_times:
        return metres, None

    spent = np.diff(activity.track_times)
    spent[np.diff(line.vertices_at) == 0] = 0  # A drive, or nothing recorded
    times = np.concatenate([[0], np.cumsum(spent)])

    def time_at(at):
        return np.interp(at, line.vertices_at, times)

    position, half = position[on], weight[on] / 2
    seconds = (time_at(position + half) - time_at(position - half)).sum()
    return metres, round(float(seconds)) or None


def _within(position, ranges):
    """Which positions are in any of the (start, end) ranges."""
    inside = np.zeros(len(position), dtype=bool)
    for start, end in ranges:
        inside |= (position >= start) & (position <= end)
    return inside


def _between_points(hike: TrailLine, trail: TrailLine, local, nearby, off):
    """
    Where a recording has two points on the trail and nothing in between, so that a
    straight line cuts the trail's corners. `off` are positions on the hike that aren't
    near the trail. Returns the parts of the hike that followed the trail after all, the
    parts of the trail they are on, and those that weren't recorded.
    """
    apart = np.hypot(*np.diff(local(hike.vertices), axis=0).T) >= MIN_APART_M
    recorded = np.diff(hike.vertices_at) > 0
    strays = np.zeros(len(recorded), dtype=bool)
    at = np.searchsorted(hike.vertices_at, off, side="right") - 1
    strays[np.clip(at, 0, len(strays) - 1)] = True
    unrecorded = np.zeros(len(recorded), dtype=bool)
    unrecorded[np.asarray(hike.gaps, dtype=int) - 1] = True
    steps = np.flatnonzero(apart & ((strays & recorded) | unrecorded))
    if not len(steps):
        return [], [], []

    # Every place on the trail that each of the points is near
    ends = np.union1d(steps, steps + 1)
    points, trail_flat = local(hike.vertices[ends]), local(trail.points)
    segments = _tree(trail_flat[nearby], trail_flat[nearby + 1])
    point, segment = segments.query(
        shapely.points(points), "dwithin", settings.MATCH_BUFFER_METERS
    )
    segment = nearby[segment]
    start = trail_flat[segment]
    along = trail_flat[segment + 1] - start
    share = ((points[point] - start) * along).sum(axis=1) / (along**2).sum(axis=1)
    place = trail.at[segment] + np.clip(share, 0, 1) * trail.steps[segment]
    order = np.argsort(point, kind="stable")
    places = np.split(place[order], np.cumsum(np.bincount(point, minlength=len(ends))))

    on_hike, on_trail, missing = [], [], []
    for step in steps:
        a = places[np.searchsorted(ends, step)]
        b = places[np.searchsorted(ends, step + 1)]
        if not len(a) or not len(b):
            continue
        away = np.abs(a[:, None] - b[None, :])
        first, second = np.unravel_index(away.argmin(), away.shape)
        straight = np.hypot(*np.diff(local(hike.vertices[step : step + 2]), axis=0)[0])
        if away[first, second] > MAX_DETOUR * straight:
            continue
        part = tuple(sorted((float(a[first]), float(b[second]))))
        if recorded[step]:
            on_hike.append(tuple(hike.vertices_at[step : step + 2]))
            on_trail.append(part)
        else:
            missing.append(part)
    return on_hike, on_trail, missing


class _Hike:
    """A hike's line, ready to compare with one trail after another."""

    def __init__(self, line: TrailLine):
        self.line = line
        self.local = _Local(line)
        self.step = max(SAMPLE_STEP_M, line.length / MAX_SAMPLES)
        flat = self.local(line.points)
        self.low, self.high = flat.min(axis=0), flat.max(axis=0)
        moving = np.flatnonzero(line.steps > 0)
        points, self.position, self.weight = _samples(line, moving, flat, self.step)
        self.points = shapely.points(points)
        self.tree = _tree(flat[moving], flat[moving + 1])

    def near(self, trail: TrailLine, trail_flat, buffer_m: float):
        """The trail's segments that are near the hike. No others matter."""
        segments = _segments_near(self.low, self.high, trail, trail_flat, buffer_m)
        lines = np.stack([trail_flat[segments], trail_flat[segments + 1]], axis=1)
        found = self.tree.query(shapely.linestrings(lines), "dwithin", buffer_m)[0]
        return segments[np.unique(found)]


def fit_hike(
    line: TrailLine, trail: TrailLine, buffer_m: float = settings.MATCH_BUFFER_METERS
) -> Optional[Fit]:
    """Compare both ways: hike along trail, and trail along hike. None if they never meet."""
    return _fit(_Hike(line), trail, buffer_m) if line.length > 0 else None


def _fit(
    hike: _Hike, trail: TrailLine, buffer_m: float = settings.MATCH_BUFFER_METERS
) -> Optional[Fit]:
    if trail.length == 0:
        return None
    trail_flat = hike.local(trail.points)
    nearby = hike.near(trail, trail_flat, buffer_m)
    if not len(nearby):
        return None

    line, step = hike.line, hike.step
    on = _near(hike.points, _tree(trail_flat[nearby], trail_flat[nearby + 1]), buffer_m)
    on_hike, followed, missing = _between_points(
        line, trail, hike.local, nearby, hike.position[~on]
    )
    on |= _within(hike.position, on_hike)
    on_trail = float(hike.weight[on].sum() / hike.weight.sum())

    points, position, weight = _samples(trail, nearby, trail_flat, step)
    hiked = _near(shapely.points(points), hike.tree, buffer_m)
    hiked |= _within(position, followed)
    if not hiked.any():
        return None
    position, weight = position[hiked], weight[hiked]

    # The hike may also touch the trail elsewhere, so keep its main continuous part.
    longest_break = max(MAX_BREAK_M, MAX_BREAK_SHARE * line.length)
    breaks = np.flatnonzero(np.diff(position) > longest_break) + 1
    # A gap in the recording doesn't end it, if enough on both sides was recorded. If
    # too little was, only what is between gaps was hiked for certain.
    apart = np.flatnonzero(np.diff(position) > MIN_APART_M) + 1
    in_gap = _within((position[apart - 1] + position[apart]) / 2, missing)
    fits = [
        _main_part(trail, on_trail, position, weight, divided_at, step)
        for divided_at in (
            np.setdiff1d(breaks, apart[in_gap]),
            breaks,
            np.union1d(breaks, apart[in_gap]),
        )
    ]
    return next((fit for fit in fits if fit.is_hiked), fits[1])


def _main_part(
    trail: TrailLine, on_trail: float, position, weight, breaks, step: float
) -> Fit:
    """The longest of the parts of a trail that a hike covers, divided at `breaks`."""
    parts = [
        (float(w.sum()), max(float(p[0] - w[0] / 2), 0.0), float(p[-1] + w[-1] / 2))
        for p, w in zip(np.split(position, breaks), np.split(weight, breaks))
    ]
    covered, start_m, end_m = max(parts)
    fit = Fit(on_trail, start_m, min(end_m, trail.length), covered)
    if trail.is_loop and len(parts) > 1:
        fit = _join_across_seam(fit, parts, trail.length, step)
    return fit


def _join_across_seam(fit: Fit, parts: list, length_m: float, step: float) -> Fit:
    """A loop's line has to start somewhere, and the hike may go on past that point."""
    (first_covered, first_start, first_end), (last_covered, last_start, last_end) = (
        parts[0],
        parts[-1],
    )
    hiked = first_end + length_m - last_start
    if (
        first_start > 2 * step
        or last_end < length_m - 2 * step
        or first_covered + last_covered <= fit.covered_m
        # Only touched the other side, as every hike that starts at the seam does
        or min(first_end, length_m - last_start) <= end_tolerance(hiked)
    ):
        return fit
    covered = first_covered + last_covered
    if length_m - hiked <= 2 * whole_tolerance(length_m):
        return Fit(fit.on_trail, 0.0, length_m, covered)
    return Fit(fit.on_trail, last_start, length_m + first_end, covered, wraps=True)


def calculate_overlap(
    activity_shape: LineString,
    route_shape: LineString,
    buffer_m: float = settings.MATCH_BUFFER_METERS,
) -> float:
    """The share of the activity that lies on the route."""
    fit = fit_hike(TrailLine.of(activity_shape), TrailLine.of(route_shape), buffer_m)
    return fit.on_trail if fit else 0.0


def _metres_away(hike: TrailLine, trail: TrailLine) -> float:
    """How far a recording's points are from a trail, on average over those near it."""
    local = _Local(hike)
    trail_flat = local(trail.points)
    _, away = _tree(trail_flat[:-1], trail_flat[1:]).query_nearest(
        shapely.points(local(hike.vertices)),
        max_distance=settings.MATCH_BUFFER_METERS,
        return_distance=True,
        all_matches=False,
    )
    return float(away.mean()) if len(away) else settings.MATCH_BUFFER_METERS


def _score(on_trail: float, covered: float) -> float:
    covered = min(covered, 1.0)
    return 2 * on_trail * covered / (on_trail + covered)


def _nearby_trails(hike: TrailLine, session: Session) -> list[CanonicalRoute]:
    (west, south), (east, north) = hike.points.min(axis=0), hike.points.max(axis=0)
    margin = 0.001  # About 100 m, well over the buffer
    box = func.ST_MakeEnvelope(
        float(west - margin),
        float(south - margin),
        float(east + margin),
        float(north + margin),
        4326,
    )
    return session.exec(
        select(CanonicalRoute)
        .where(CanonicalRoute.parent_id.is_(None))
        .where(CanonicalRoute.geometry.op("&&")(box))
        .order_by(CanonicalRoute.id)
    ).all()


def find_match(
    hike: TrailLine, session: Session
) -> tuple[
    Optional[tuple[CanonicalRoute, float]], Optional[tuple[CanonicalRoute, Fit]]
]:
    """
    The trail or section the hike covers from end to end, with a score up to 1, and
    otherwise the trail to offer: one it covers part of, or one it covers and then
    leaves. At most one of the two is set.
    """
    matches, partial, mixed = [], [], []
    if hike.length == 0:
        return None, None
    prepared = _Hike(hike)
    for trail in _nearby_trails(hike, session):
        line = TrailLine.of(trail.geometry)
        fit = _fit(prepared, line)
        if not fit or not fit.is_hiked:
            continue
        if not fit.is_solid:
            if fit.on_trail >= MOST_OF_HIKE and covers_whole(
                fit.start_m, fit.end_m, line.length
            ):
                whole = Fit(fit.on_trail, 0.0, line.length, fit.covered_m)
                mixed.append((round(fit.on_trail, 1), line.length, trail, whole))
            continue
        if fit.wraps:
            continue  # A section has one start and end, so it can't cross the seam
        if covers_whole(fit.start_m, fit.end_m, line.length):
            score = _score(fit.on_trail, fit.covered_m / line.length)
            matches.append((round(score, 2), 1, trail))
            continue
        section = find_section(trail.id, fit.start_m, fit.end_m, session)
        if section:
            score = _score(fit.on_trail, fit.covered_m / section.length_m)
            matches.append((round(score, 2), 0, section))
        elif fit.end_m - fit.start_m >= MIN_SECTION_M:
            # Where trails share a path, the one hiked most of is the better guess
            partial.append(
                (round(fit.on_trail, 1), fit.covered_m / line.length, trail, fit)
            )

    if matches:
        best = max(m[:2] for m in matches)
        routes = [m[2] for m in matches if m[:2] == best]
        if len(routes) > 1:  # Such as two paths side by side
            routes.sort(
                key=lambda r: (_metres_away(hike, TrailLine.of(r.geometry)), r.id)
            )
        return (routes[0], best[0]), None
    if partial or mixed:
        _, _, trail, fit = max(partial or mixed, key=lambda p: (p[0], p[1], -p[2].id))
        return None, (trail, fit)
    return None, None


def without_repeats(
    activity: Activity, found: list[tuple[CanonicalRoute, Fit]]
) -> list[tuple[CanonicalRoute, Fit]]:
    """
    Of the trails a hike went along, those that each account for a stretch of it the
    others don't. Trails that share a path would otherwise all be offered.
    """
    if not found:
        return []
    hike = _Hike(hike_line(activity))
    masks = []
    for trail, _ in found:
        flat = hike.local(TrailLine.of(trail.geometry).points)
        segments = _tree(flat[:-1], flat[1:])
        masks.append(_near(hike.points, segments, settings.MATCH_BUFFER_METERS))
    covered = np.zeros(len(hike.weight), dtype=bool)
    kept: set[int] = set()
    while True:
        new = [float(hike.weight[mask & ~covered].sum()) for mask in masks]
        # Of those with about the most new ground, the one hiked most completely
        best = max(
            (i for i in range(len(found)) if new[i] >= 0.95 * max(new)),
            key=lambda i: (
                found[i][1].covered_m / trail_length(found[i][0]),
                -found[i][0].id,
            ),
        )
        # One is always offered, however short the hike
        if best in kept or (kept and new[best] < MIN_SECTION_M):
            return [f for i, f in enumerate(found) if i in kept]
        kept.add(best)
        covered |= masks[best]


def trails_on_hike(
    activity: Activity, session: Session
) -> list[tuple[CanonicalRoute, Fit]]:
    """Every trail, or part of one, that a recorded hike went along, most hiked first."""
    if activity.raw_polyline is None:
        return []
    hike = hike_line(activity)
    if hike.length == 0:
        return []
    prepared = _Hike(hike)
    found = []
    for trail in _nearby_trails(hike, session):
        line = TrailLine.of(trail.geometry)
        fit = _fit(prepared, line)
        # Short stretches are where the hike only crossed or shared a trail
        if not fit or not fit.is_hiked or fit.wraps or fit.covered_m < MIN_SECTION_M:
            continue
        if covers_whole(fit.start_m, fit.end_m, line.length):
            fit = Fit(fit.on_trail, 0.0, line.length, fit.covered_m)
        elif fit.end_m - fit.start_m < MIN_SECTION_M:
            continue
        found.append((trail, fit))
    return sorted(found, key=lambda f: (-f[1].on_trail, f[0].id))


def hike_line(activity: Activity) -> TrailLine:
    """The recorded track, without the straight lines across its gaps, or drives."""
    line = TrailLine.of(activity.raw_polyline, activity.track_breaks)
    driven = _driven(line, activity.track_times)
    if len(driven):
        breaks = np.union1d(activity.track_breaks or [], driven).astype(int)
        walked = TrailLine(line.vertices, breaks.tolist())
        # Of a recording that is all fast, a bike ride say, no part is the hike
        if walked.length >= MIN_SECTION_M:
            walked.gaps = line.gaps
            walked.has_drive = True
            return walked
    return line


def _driven(line: TrailLine, times: Optional[list]) -> np.ndarray:
    """The vertices of a recording that were reached by car."""
    if not times or len(times) != len(line.vertices):
        return np.array([], dtype=int)
    at, times = line.vertices_at, np.asarray(times, dtype=float)
    # The speed from each vertex to the first one two minutes later
    later = np.searchsorted(times, times + DRIVE_S)
    first = np.flatnonzero(later < len(times))
    later = later[first]
    speed = (at[later] - at[first]) / (times[later] - times[first])
    in_window = np.zeros(len(times), dtype=int)
    np.add.at(in_window, first[speed > DRIVE_MPS], 1)
    np.add.at(in_window, later[speed > DRIVE_MPS], -1)
    # That can reach into the walking on either side
    fast = np.diff(at) > 0.6 * DRIVE_MPS * np.diff(times)
    driven = np.flatnonzero((np.cumsum(in_window)[:-1] > 0) & fast & (np.diff(at) > 0))
    for a, b in zip(driven, driven[1:]):
        if b > a + 1 and at[b] - at[a + 1] < MAX_TRAFFIC_M:
            driven = np.union1d(driven, np.arange(a + 1, b))
    return driven + 1


def match_activity_to_route(
    activity_id: str, session: Optional[Session] = None
) -> Optional[Tuple[int, float]]:
    """
    Attempts to match an activity to a trail or section.
    Returns (route_id, confidence) if a match is found, else None. An activity that
    covers only part of a trail is left unmatched, with a suggestion saved for it.
    """
    if session is None:
        with Session(engine) as new_session:
            return _match_activity_to_route_with_session(activity_id, new_session)
    else:
        return _match_activity_to_route_with_session(activity_id, session)


def _match_activity_to_route_with_session(
    activity_id: str, session: Session
) -> Optional[Tuple[int, float]]:
    activity = session.get(Activity, activity_id)
    if not activity:
        logger.error(f"Activity {activity_id} not found.")
        return None

    if activity.raw_polyline is None:
        return None  # Logged by hand: there is no track to match

    hike = hike_line(activity)
    match, partial = find_match(hike, session)
    if match and hike.has_drive:  # The hiker should see that before it is ranked
        match, partial = None, _as_offer(match, session)
    if match:
        route, score = match
        activity.canonical_route_id = route.id
        activity.match_confidence = score
        session.add(activity)
        session.commit()
        logger.info(
            f"Matched activity {activity_id} to route {route.id} (confidence: {score:.2f})"
        )
        return route.id, score

    _save_suggestion(activity, partial, session)
    logger.info(
        f"No match for activity {activity_id}"
        + (f"; it covers part of route {partial[0].id}" if partial else "")
    )
    return None


def _as_offer(
    match: tuple[CanonicalRoute, float], session: Session
) -> tuple[CanonicalRoute, Fit]:
    """A trail or section that matched, as one for the hiker to confirm."""
    route, score = match
    length_m = trail_length(route)
    if not route.parent_id:
        return route, Fit(score, 0.0, length_m, length_m)
    trail = session.get(CanonicalRoute, route.parent_id)
    return trail, Fit(score, route.start_m, route.end_m, length_m)


def leave_out_drive(activity: Activity, route: CanonicalRoute) -> None:
    """Shows only what was on its trail for a hike whose recording has a drive in it."""
    if activity.raw_polyline is None or not hike_line(activity).has_drive:
        return
    metres, seconds = measure_on_trail(activity, route)
    if metres:
        activity.on_trail_m, activity.on_trail_s = metres, seconds


def _save_suggestion(
    activity: Activity, partial: Optional[tuple[CanonicalRoute, Fit]], session: Session
) -> SectionSuggestion:
    trail, fit = partial or (None, None)
    values = {
        "route_id": trail.id if trail else None,
        "start_m": fit.start_m if fit else None,
        "end_m": fit.end_m if fit else None,
    }
    # Two requests can check the same activity at once
    session.exec(
        insert(SectionSuggestion)
        .values(activity_id=activity.id, **values)
        .on_conflict_do_update(index_elements=["activity_id"], set_=values)
    )
    session.commit()
    return SectionSuggestion(activity_id=activity.id, **values)


def is_whole_trail(suggestion: SectionSuggestion, trail: CanonicalRoute) -> bool:
    return covers_whole(suggestion.start_m, suggestion.end_m, trail_length(trail))


def get_suggestion(activity: Activity, session: Session) -> Optional[SectionSuggestion]:
    """The trail, or part of one, to offer for an unmatched hike, worked out if needed."""
    if activity.canonical_route_id is not None or activity.raw_polyline is None:
        return None
    saved = session.get(SectionSuggestion, activity.id)
    if not saved:
        # Never checked, or trails were imported since. Assigning the hike is left to
        # its owner here, because this runs when they only look at their list.
        match, partial = find_match(hike_line(activity), session)
        if match:  # The trail or section exists already, so offer it
            partial = _as_offer(match, session)
        saved = _save_suggestion(activity, partial, session)
    return saved if saved.route_id else None


def describe_suggestion(activity: Activity, session: Session) -> Optional[dict]:
    """The suggestion as the API returns it."""
    suggestion = get_suggestion(activity, session)
    if not suggestion:
        return None
    trail = session.get(CanonicalRoute, suggestion.route_id)
    return describe_part(trail, suggestion.start_m, suggestion.end_m, session)


def describe_part(
    trail: CanonicalRoute, start_m: float, end_m: float, session: Session
) -> dict:
    """All or part of a trail, as the API returns it."""
    is_whole = covers_whole(start_m, end_m, trail_length(trail))
    existing = None if is_whole else find_section(trail.id, start_m, end_m, session)
    if is_whole:
        name = trail.name
    elif existing:
        name = existing.name
    else:
        name = default_name(trail, start_m, end_m, session)
    return {
        "trail": {
            "id": trail.id,
            "name": trail.name,
            "length_m": trail_length(trail),
            **line_facts(trail),
        },
        "start_m": start_m,
        "end_m": end_m,
        "name": name,
        "is_whole": is_whole,
        "existing_section": {"id": existing.id, "name": existing.name}
        if existing
        else None,
    }
