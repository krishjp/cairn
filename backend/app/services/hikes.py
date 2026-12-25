"""Changes to a hike that also apply to the other trails it covered."""

from sqlmodel import Session, update

from app.models.models import Activity


def set_hidden(activity: Activity, is_hidden: bool, session: Session) -> None:
    """
    Hides or shows a hike, with the other trails it covered. Asked of one of those,
    it goes for the whole recording.
    """
    recording = activity.part_of_id or activity.id
    session.exec(
        update(Activity)
        .where((Activity.id == recording) | (Activity.part_of_id == recording))
        .values(is_ignored=is_hidden)
    )
