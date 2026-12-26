"""Changes to a hike that also apply to the other trails it covered."""

from sqlmodel import Session, select, update

from app.models.models import Activity
from app.services.reviews import averages, settle


def set_hidden(activity: Activity, is_hidden: bool, session: Session) -> None:
    """
    Hides or shows a hike, with the other trails it covered. Asked of one of those,
    it goes for the whole recording.
    """
    recording = activity.part_of_id or activity.id
    hikes = (Activity.id == recording) | (Activity.part_of_id == recording)
    route_ids = session.exec(select(Activity.canonical_route_id).where(hikes)).all()
    # A hidden hike's review stops counting towards its trail's score
    before = averages(activity.user_id, route_ids, session)
    session.exec(update(Activity).where(hikes).values(is_ignored=is_hidden))
    settle(activity.user_id, before, session)
