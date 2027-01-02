"""Creating accounts, and describing them to their owner."""

from typing import Optional

from sqlmodel import Session, select

from app.services.review_photos import avatar_urls
from app.models.models import AuthIdentity, StravaAccount, User

EMAIL_PROVIDER = "email"


def unique_username(display_name: str, session: Session) -> str:
    base = "".join(c for c in display_name.lower() if c.isalnum()) or "hiker"
    username = base
    count = 1
    while session.exec(select(User).where(User.username == username)).first():
        username = f"{base}{count}"
        count += 1
    return username


def find_user_by_email(email: str, session: Session) -> Optional[User]:
    return session.exec(
        select(User)
        .join(AuthIdentity, AuthIdentity.user_id == User.id)
        .where(AuthIdentity.provider == EMAIL_PROVIDER, AuthIdentity.subject == email)
    ).first()


def own_profile(user: User, session: Session) -> dict:
    """The user as shown to themselves. Has private details, so never use it for others."""
    email = session.exec(
        select(AuthIdentity.subject).where(
            AuthIdentity.user_id == user.id, AuthIdentity.provider == EMAIL_PROVIDER
        )
    ).first()
    methods = session.exec(
        select(AuthIdentity.provider).where(AuthIdentity.user_id == user.id).distinct()
    ).all()
    strava = session.exec(
        select(StravaAccount.strava_id).where(StravaAccount.user_id == user.id)
    ).first()
    profile = user.model_dump(exclude={"token_version"})
    return {
        **profile,
        "email": email,
        "sign_in_methods": sorted(methods),
        "strava_linked": strava is not None,
        "avatar": avatar_urls([user.id], session).get(user.id),
    }
