"""Changes to a hike that also apply to the other trails it covered."""

from sqlmodel import Session, update

from app.models.models import Activity


def set_hidden(activity: Activity, is_hidden: bool, session: Session) -> None:
    """Hides or shows a hike, with the other trails it covered."""
    session.exec(
        update(Activity)
        .where((Activity.id == activity.id) | (Activity.part_of_id == activity.id))
        .values(is_ignored=is_hidden)
    )
