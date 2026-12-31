import uuid
from typing import Annotated, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field, StringConstraints
from sqlmodel import Session, select

from app.api.v1.endpoints.activities import RouteName
from app.core.db import get_session
from app.services.approaches import (
    ApproachError,
    keep_as_is,
    start_at,
    waiting_approaches,
)
from app.services.ends import end_at_place, keep_whole, waiting_ends
from app.services.notices import (
    NoticeError,
    NoticeFields,
    add_notice,
    edit_notice,
    end_notice,
    open_notices,
)
from app.services.official import skip_official, use_official, waiting_official
from app.services.renaming import rename
from app.services.proposals import ProposalError, approve, decline, waiting_proposals
from app.api.deps import get_current_admin_user
from app.models.models import CanonicalRoute, ImportedArea, User

router = APIRouter()


class Declined(BaseModel):
    note: Optional[str] = Field(default=None, max_length=300)


@router.get("/imported-areas")
def get_imported_areas(
    session: Session = Depends(get_session),
    current_admin: User = Depends(get_current_admin_user),
):
    """The boxes that trails were imported for, as [west, south, east, north]."""
    return [
        [area.west, area.south, area.east, area.north]
        for area in session.exec(select(ImportedArea)).all()
    ]


@router.get("/proposals")
def get_proposals(
    limit: int = Query(20, ge=0, le=50),
    q: str = Query("", max_length=100),
    session: Session = Depends(get_session),
    current_admin: User = Depends(get_current_admin_user),
):
    """Routes named by hikers that wait for approval, and how many there are."""
    return waiting_proposals(limit, session, q.strip())


@router.post("/proposals/{activity_id}/approve")
def approve_proposal(
    activity_id: uuid.UUID,
    route: RouteName,
    session: Session = Depends(get_session),
    current_admin: User = Depends(get_current_admin_user),
):
    """Publish a route under this name, which the admin may have changed."""
    try:
        return {"route_id": approve(activity_id, route.name, current_admin, session)}
    except ProposalError as e:
        raise HTTPException(status_code=e.status, detail=str(e))


@router.post("/proposals/{activity_id}/decline")
def decline_proposal(
    activity_id: uuid.UUID,
    reason: Declined,
    session: Session = Depends(get_session),
    current_admin: User = Depends(get_current_admin_user),
):
    """Turn a route down, with a note the hiker can read."""
    note = (reason.note or "").strip() or None
    try:
        decline(activity_id, note, current_admin, session)
    except ProposalError as e:
        raise HTTPException(status_code=e.status, detail=str(e))
    return {"status": "success"}


class StartingPlace(BaseModel):
    """One of the places sent with the trail, as [longitude, latitude]."""

    at: tuple[float, float]


TrailName = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=3, max_length=100)
]


class Renamed(BaseModel):
    """A name for the trail, if the admin changed it."""

    name: Optional[TrailName] = None


class Ending(StartingPlace, Renamed):
    pass


class Starts(StartingPlace):
    """The first keeps the trail's hikes and ratings; `also` become trails of their own."""

    also: list[tuple[float, float]] = Field(default=[], max_length=5)
    # For `at` and then each of `also`, where the admin changed the name
    names: list[Optional[TrailName]] = Field(default=[], max_length=6)


@router.get("/approaches")
def get_approaches(
    limit: int = Query(20, ge=0, le=50),
    q: str = Query("", max_length=100),
    session: Session = Depends(get_session),
    current_admin: User = Depends(get_current_admin_user),
):
    """Imported trails that start partway along another, and how many there are."""
    return waiting_approaches(limit, session, q.strip())


@router.post("/approaches/{route_id}/start")
def choose_start(
    route_id: int,
    place: Starts,
    session: Session = Depends(get_session),
    current_admin: User = Depends(get_current_admin_user),
):
    """Make the trail start here, adding the way to where it started before."""
    try:
        length = start_at(route_id, place.at, session, place.also, place.names)
        return {"length_m": length}
    except ApproachError as e:
        raise HTTPException(status_code=e.status, detail=str(e))


@router.post("/approaches/{route_id}/keep")
def keep_trail(
    route_id: int,
    new: Optional[Renamed] = None,
    session: Session = Depends(get_session),
    current_admin: User = Depends(get_current_admin_user),
):
    """Leave the trail as it is, and don't ask again."""
    try:
        keep_as_is(route_id, session, new and new.name)
    except ApproachError as e:
        raise HTTPException(status_code=e.status, detail=str(e))
    return {"status": "success"}


@router.get("/ends")
def get_ends(
    limit: int = Query(20, ge=0, le=50),
    q: str = Query("", max_length=100),
    session: Session = Depends(get_session),
    current_admin: User = Depends(get_current_admin_user),
):
    """Trails that go on past the place they are named after, and how many there are."""
    return waiting_ends(limit, session, q.strip())


@router.post("/ends/{route_id}/end")
def choose_end(
    route_id: int,
    start: Ending,
    session: Session = Depends(get_session),
    current_admin: User = Depends(get_current_admin_user),
):
    """End the trail at the place it is named after, starting from this end of it."""
    try:
        return {"length_m": end_at_place(route_id, start.at, session, start.name)}
    except ApproachError as e:
        raise HTTPException(status_code=e.status, detail=str(e))


@router.post("/ends/{route_id}/keep")
def keep_end(
    route_id: int,
    new: Optional[Renamed] = None,
    session: Session = Depends(get_session),
    current_admin: User = Depends(get_current_admin_user),
):
    """Leave the trail as it is, and don't ask again."""
    try:
        keep_whole(route_id, session, new and new.name)
    except ApproachError as e:
        raise HTTPException(status_code=e.status, detail=str(e))
    return {"status": "success"}


@router.get("/official")
def get_official(
    limit: int = Query(20, ge=0, le=50),
    q: str = Query("", max_length=100),
    session: Session = Depends(get_session),
    current_admin: User = Depends(get_current_admin_user),
):
    """Official trails that differ from ours or that we don't have."""
    return waiting_official(limit, session, q.strip())


@router.post("/official/{trail_id}/use")
def take_official(
    trail_id: int,
    new: Optional[RouteName] = None,
    session: Session = Depends(get_session),
    current_admin: User = Depends(get_current_admin_user),
):
    """Use the official line for our trail, or add the trail, under a name if sent."""
    try:
        return {"route_id": use_official(trail_id, new and new.name, session)}
    except ApproachError as e:
        raise HTTPException(status_code=e.status, detail=str(e))


@router.post("/official/{trail_id}/skip")
def leave_official(
    trail_id: int,
    session: Session = Depends(get_session),
    current_admin: User = Depends(get_current_admin_user),
):
    """Keep our line, or leave the trail out, and don't ask again."""
    try:
        skip_official(trail_id, session)
    except ApproachError as e:
        raise HTTPException(status_code=e.status, detail=str(e))
    return {"status": "success"}


@router.get("/notices")
def get_notices(
    session: Session = Depends(get_session),
    current_admin: User = Depends(get_current_admin_user),
):
    """Notices that weren't ended, those checked longest ago first."""
    return open_notices(session)


@router.post("/trails/{route_id}/notices")
def create_notice(
    route_id: int,
    notice: NoticeFields,
    session: Session = Depends(get_session),
    current_admin: User = Depends(get_current_admin_user),
):
    """Tell hikers about a permit, a closure or something to be careful about."""
    try:
        return add_notice(route_id, notice, session)
    except NoticeError as e:
        raise HTTPException(status_code=e.status, detail=str(e))


@router.put("/notices/{notice_id}")
def change_notice(
    notice_id: int,
    notice: NoticeFields,
    session: Session = Depends(get_session),
    current_admin: User = Depends(get_current_admin_user),
):
    """Replace all of a notice's fields."""
    try:
        return edit_notice(notice_id, notice, session)
    except NoticeError as e:
        raise HTTPException(status_code=e.status, detail=str(e))


@router.post("/notices/{notice_id}/end")
def take_down_notice(
    notice_id: int,
    session: Session = Depends(get_session),
    current_admin: User = Depends(get_current_admin_user),
):
    """Stop showing a notice."""
    try:
        end_notice(notice_id, session)
    except NoticeError as e:
        raise HTTPException(status_code=e.status, detail=str(e))
    return {"status": "success"}


@router.put("/trails/{route_id}/name")
def rename_trail(
    route_id: int,
    new: Renamed,
    session: Session = Depends(get_session),
    current_admin: User = Depends(get_current_admin_user),
):
    """Call a trail something else. Its old name still finds it."""
    route = session.get(CanonicalRoute, route_id, with_for_update=True)
    if not route or route.parent_id is not None:
        raise HTTPException(status_code=404, detail="Trail not found")
    rename(route, new.name, session)
    session.commit()
    return {"name": route.name}
