"""Who has blocked whom. It works both ways, whoever did it."""

import uuid

from sqlmodel import Session, select, union

from app.models.models import Block


def blocked_with(user_id: uuid.UUID):
    """Selects everyone this person has blocked or been blocked by."""
    return union(
        select(Block.blocked_id).where(Block.blocker_id == user_id),
        select(Block.blocker_id).where(Block.blocked_id == user_id),
    )


def is_blocked(user_id: uuid.UUID, other_id: uuid.UUID, session: Session) -> bool:
    return bool(
        session.get(Block, (user_id, other_id))
        or session.get(Block, (other_id, user_id))
    )
