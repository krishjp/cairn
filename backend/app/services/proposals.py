"""Routes that hikers name themselves, which an admin approves before anyone sees them."""

import hashlib
import json
import logging
import uuid
from collections import OrderedDict
from datetime import datetime
from typing import Optional

import numpy as np
from geoalchemy2.shape import from_shape
from shapely.geometry import LineString
from sqlmodel import Session, delete, func, select

from app.core.config import settings
from app.core.rate_limit import RateLimiter
from app.models.models import (
    SOURCE_GPX,
    Activity,
    CanonicalRoute,
    RouteProposal,
    SectionSuggestion,
    User,
    as_utc,
)
from app.services import gap_fill
from app.services.geometry import simplify_geometry
from app.services.matching import hike_line, leave_out_drive, trails_on_hike
from app.services.sections import MIN_SECTION_M
from app.services.trail_line import TrailLine, geodesic_length

logger = logging.getLogger(__name__)

# Left off both ends, since a recording can start at someone's home or car
HIDDEN_ENDS_M = 200.0  # Shown to hikers as a tenth of a mile
# A pause leaves a small jump. Across a bigger one, nobody knows where the path goes.
MAX_GAP_M = 100.0
# A gap up to this long can be estimated from mapped paths, for the hiker to confirm
MAX_FILL_GAP_M = 2000.0
# How far an estimate's ends may be from the gap it was made for
FILL_REACH_M = 60.0
# For drawing the route to an admin
MAX_LINE_POINTS = 500
GAPS = "This recording has gaps, so it can't become a route."

new_proposals = RateLimiter(limit=20, seconds=60 * 60)
# Each asks the public map server
new_estimates = RateLimiter(limit=20, seconds=60 * 60)
# What a hiker was last shown, so that sending it doesn't ask the map again
_estimates: OrderedDict = OrderedDict()
MAX_REMEMBERED = 200


class ProposalError(ValueError):
    """The message is shown to the user."""

    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


def _longest_walk(activity: Activity) -> tuple[np.ndarray, list[int]]:
    """The points of a recording between its drives, and the gaps in them."""
    line = hike_line(activity)
    if not line.has_drive:
        return line.vertices, line.gaps
    # Only a gap or a drive gets anywhere without adding length
    moved = (np.diff(line.vertices, axis=0) != 0).any(axis=1)
    skipped = np.flatnonzero(moved & (np.diff(line.vertices_at) == 0)) + 1
    edges = [0, *np.setdiff1d(skipped, line.gaps), len(line.vertices)]
    start, end = max(
        zip(edges, edges[1:]),
        key=lambda walk: line.vertices_at[walk[1] - 1] - line.vertices_at[walk[0]],
    )
    return line.vertices[start:end], [i - start for i in line.gaps if start < i < end]


def _walk(activity: Activity) -> tuple[np.ndarray, list[int]]:
    """The points a route would be made of, and where the gaps too wide to cross are."""
    if activity.source != SOURCE_GPX:
        # Strava's terms don't let others see what came from it
        raise ProposalError("Only a hike from a GPX file or a recording can be named.")
    points, breaks = _longest_walk(activity)
    wide = [i for i in breaks if geodesic_length(points[i - 1 : i + 1]) > MAX_GAP_M]
    return points, wide


def _build(
    activity: Activity, fill: Optional[list] = None
) -> tuple[LineString, Optional[dict]]:
    """
    The route a recording would become, and the metres of it that are estimated.
    Raises ProposalError if it can't be one.
    """
    points, wide = _walk(activity)
    filled = None
    if wide:
        if fill is None or len(wide) > 1:
            raise ProposalError(GAPS)
        i = wide[0]
        if (
            geodesic_length([points[i - 1], fill[0]]) > FILL_REACH_M
            or geodesic_length([fill[-1], points[i]]) > FILL_REACH_M
        ):
            raise ProposalError(GAPS)  # Made for another recording of this hike
        points = np.concatenate([points[:i], np.asarray(fill), points[i:]])
        filled = (i - 1, i + len(fill))  # The last point before, and first after
    whole = TrailLine(points)
    if whole.length - 2 * HIDDEN_ENDS_M < MIN_SECTION_M:
        raise ProposalError("This hike is too short to become a route.")
    line = simplify_geometry(
        whole.slice(HIDDEN_ENDS_M, whole.length - HIDDEN_ENDS_M), 0.00002
    )
    if filled is None:
        return line, None
    length = TrailLine.of(line).length
    start_m, end_m = (
        float(min(max(whole.vertices_at[i] - HIDDEN_ENDS_M, 0), length)) for i in filled
    )
    return line, {"start_m": start_m, "end_m": end_m}


def _line_of(activity: Activity, fill: Optional[list] = None) -> LineString:
    return _build(activity, fill)[0]


def _estimate_id(fill: list) -> str:
    return hashlib.sha256(json.dumps(fill).encode()).hexdigest()[:16]


def _estimate(activity: Activity, user: User) -> Optional[list]:
    """A way across the recording's gap, or None if it has none."""
    points, wide = _walk(activity)
    if not wide:
        return None
    if len(wide) > 1:
        raise ProposalError(
            "This recording stopped more than once, so it can't become a route."
        )
    a, b = points[wide[0] - 1], points[wide[0]]
    if geodesic_length([a, b]) > MAX_FILL_GAP_M:
        raise ProposalError(GAPS)
    if not new_estimates.allow(user.id):
        raise ProposalError("Please try again in an hour.", 429)
    try:
        fill = gap_fill.find_path(a.tolist(), b.tolist())
    except gap_fill.MapUnavailable:
        raise ProposalError(
            "The map service is busy, so the gap can't be filled in. Try again soon.",
            503,
        )
    if fill is None:
        raise ProposalError(
            "This recording has a gap, and no mapped path explains it, "
            "so it can't become a route."
        )
    _remember(activity.id, fill)
    return fill


def _remember(activity_id: uuid.UUID, fill: list) -> None:
    _estimates[activity_id] = fill
    _estimates.move_to_end(activity_id)
    while len(_estimates) > MAX_REMEMBERED:
        _estimates.popitem(last=False)


def preview(activity_id: uuid.UUID, user: User, session: Session) -> dict:
    """What the route would look like, for its hiker to check before naming it."""
    activity = session.get(Activity, activity_id)
    if not activity or activity.user_id != user.id:
        raise ProposalError("Activity not found", 404)
    if activity.canonical_route_id is not None:
        raise ProposalError("This hike is already on a trail.", 409)
    proposal = session.get(RouteProposal, activity.id)
    if proposal and proposal.fill:  # What they agreed to before
        fill = proposal.fill
        _remember(activity.id, fill)
    else:
        fill = _estimate(activity, user)
    line, estimated = _build(activity, fill)
    if estimated is None:
        return {"estimate": None}
    return {
        "line": TrailLine.of(line).simplified(MAX_LINE_POINTS),
        "estimate": {"id": _estimate_id(fill), **estimated},
    }


def _confirmed(
    activity_id: uuid.UUID, estimate_id: str, user: User, session: Session
) -> list:
    """The estimate the hiker agreed to. Fetched before anything is locked."""
    activity = session.get(Activity, activity_id)
    if not activity or activity.user_id != user.id:
        raise ProposalError("Activity not found", 404)
    fill = _estimates.get(activity_id)
    if fill is None or _estimate_id(fill) != estimate_id:
        fill = _estimate(activity, user)
    if fill is None or _estimate_id(fill) != estimate_id:
        raise ProposalError("The estimate changed. Please look at it again.", 409)
    return fill


def _lock_activity(activity_id: uuid.UUID, session: Session) -> Optional[Activity]:
    """Held so that a hiker and an admin can't change a proposal at the same time."""
    return session.exec(
        select(Activity)
        .where(Activity.id == activity_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).first()


def _own_activity(activity_id: uuid.UUID, user: User, session: Session) -> Activity:
    activity = _lock_activity(activity_id, session)
    if not activity or activity.user_id != user.id:
        raise ProposalError("Activity not found", 404)
    return activity


def proposal_fields(proposal: Optional[RouteProposal]) -> Optional[dict]:
    """A proposal as its hiker sees it."""
    return proposal and proposal.model_dump(include={"name", "status", "note"})


def propose(
    activity_id: uuid.UUID,
    name: str,
    user: User,
    session: Session,
    estimate_id: Optional[str] = None,
) -> dict:
    """
    Send a route in for approval, or change the name of one that isn't approved.
    `estimate_id` says the hiker agreed to the estimate of that name across a gap.
    """
    fill = estimate_id and _confirmed(activity_id, estimate_id, user, session)
    activity = _own_activity(activity_id, user, session)
    if activity.canonical_route_id is not None:
        raise ProposalError("This hike is already on a trail.", 409)
    proposal = session.get(RouteProposal, activity.id, populate_existing=True)
    # Changing only the name keeps the estimate already agreed to
    fill = fill or (proposal and proposal.fill)
    _, estimated = _build(activity, fill)
    if not new_proposals.allow(user.id):
        raise ProposalError(
            "You've sent in a lot of routes. Please try again in an hour.", 429
        )
    if not proposal:
        proposal = RouteProposal(activity_id=activity.id, name=name)
    elif proposal.status == "declined":  # Back to the end of the line
        proposal.created_at = datetime.utcnow()
    proposal.name, proposal.status, proposal.note = name, "pending", None
    proposal.fill = fill if estimated else None
    session.add(proposal)
    fields = proposal_fields(proposal)
    session.commit()
    return fields


def recheck(activity: Activity, proposal: RouteProposal) -> None:
    """
    After its recording changed. One that can't be a route any more goes back to the
    hiker with the reason, since an admin couldn't look at it.
    """
    if proposal.status != "pending":
        return
    try:
        _line_of(activity, proposal.fill)
    except ProposalError as e:
        proposal.status, proposal.note = "declined", str(e)


def withdraw(activity_id: uuid.UUID, user: User, session: Session) -> None:
    """Take back a route that isn't approved. Fine if there is none."""
    _own_activity(activity_id, user, session)
    session.exec(
        delete(RouteProposal).where(
            RouteProposal.activity_id == activity_id, RouteProposal.status != "approved"
        )
    )
    session.commit()


def _waiting(columns, name: str = ""):
    """Leaves out hikes that were hidden or put on a trail since."""
    query = (
        select(*columns)
        .select_from(RouteProposal)
        .join(Activity, Activity.id == RouteProposal.activity_id)
        .join(User, User.id == Activity.user_id)
        .where(
            RouteProposal.status == "pending",
            Activity.canonical_route_id.is_(None),
            Activity.is_ignored.is_(False),
        )
    )
    if name:
        query = query.where(RouteProposal.name.icontains(name, autoescape=True))
    return query


def waiting_proposals(limit: int, session: Session, name: str = "") -> dict:
    """How many routes wait for an admin, and the ones that have waited longest."""
    rows = session.exec(
        _waiting((RouteProposal, Activity, User), name)
        .order_by(RouteProposal.created_at, RouteProposal.activity_id)
        .limit(limit)
    ).all()
    return {
        "total": session.exec(_waiting((func.count(),), name)).one(),
        "items": [_describe(*row, session) for row in rows],
    }


def _describe(
    proposal: RouteProposal, activity: Activity, hiker: User, session: Session
) -> dict:
    shape, estimated = _build(activity, proposal.fill)
    line = TrailLine.of(shape)
    return {
        "activity_id": activity.id,
        "name": proposal.name,
        "username": hiker.username,
        "sent_at": as_utc(proposal.created_at),
        "length_m": line.length,
        "line": line.simplified(MAX_LINE_POINTS),
        "estimate": estimated,
        # Known trails it goes along, which show when it is one of them already
        "trails": [
            {
                "name": trail.name,
                "share": round(fit.on_trail, 2),
                "covered": round(
                    min(fit.covered_m / TrailLine.of(trail.geometry).length, 1), 2
                ),
            }
            for trail, fit in trails_on_hike(activity, session)
        ],
    }


def _open_proposal(
    activity_id: uuid.UUID, done: str, session: Session
) -> tuple[Activity, RouteProposal]:
    activity = _lock_activity(activity_id, session)
    proposal = activity and session.get(
        RouteProposal, activity_id, populate_existing=True
    )
    if not proposal:
        raise ProposalError("This route was withdrawn.", 404)
    if proposal.status == done:  # Sent twice
        return activity, proposal
    if proposal.status != "pending":
        raise ProposalError(f"This route was already {proposal.status}.", 409)
    if activity.canonical_route_id is not None or activity.is_ignored:
        raise ProposalError("The hiker hid this hike or put it on a trail.", 409)
    return activity, proposal


def approve(activity_id: uuid.UUID, name: str, admin: User, session: Session) -> int:
    """Make the route public under the given name, with the hike on it."""
    activity, proposal = _open_proposal(activity_id, "approved", session)
    if proposal.status == "approved":
        return activity.canonical_route_id
    line = _line_of(activity, proposal.fill)
    route = CanonicalRoute(
        name=name,
        geometry=from_shape(line, srid=4326),
        length_m=TrailLine.of(line).length,
        rating_mu=5.0,
        rating_sigma=settings.RANKING_INITIAL_SIGMA,
        rating_score=5.0,
    )
    session.add(route)
    session.flush()
    route_id = route.id
    activity.canonical_route_id = route_id
    activity.match_confidence = 1.0  # It is the route
    leave_out_drive(activity, route)
    proposal.status = "approved"
    # Other hikes that matched nothing get checked against the new route
    session.exec(delete(SectionSuggestion).where(SectionSuggestion.route_id.is_(None)))
    session.commit()
    logger.info(f"Route {route_id} approved by admin {admin.id}")
    return route_id


def decline(
    activity_id: uuid.UUID, note: Optional[str], admin: User, session: Session
) -> None:
    _, proposal = _open_proposal(activity_id, "declined", session)
    if proposal.status == "declined":
        return
    proposal.status, proposal.note = "declined", note
    session.commit()
    logger.info(f"Route for hike {activity_id} declined by admin {admin.id}")
