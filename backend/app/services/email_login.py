"""Passwordless sign-in: an email with a one-time link and a one-time code."""

import hashlib
import hmac
import logging
import secrets
import smtplib
import ssl
from datetime import datetime, timedelta
from email.message import EmailMessage
from typing import Optional
from urllib.parse import urlencode

from sqlalchemy import update
from sqlmodel import Session, func, select

from app.core.config import settings
from app.models.models import EmailLogin

logger = logging.getLogger(__name__)

EXPIRE_MINUTES = 15
MAX_CODE_ATTEMPTS = 5
# Together with the attempts above, this caps guesses at a code. It also stops
# someone from flooding another person's inbox.
MAX_EMAILS_PER_HOUR = 5


class TooManyEmails(Exception):
    pass


def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _hash_code(email: str, code: str) -> str:
    # Keyed, because six digits are quick to brute-force from a plain hash
    return hmac.new(
        settings.SECRET_KEY.encode(), f"{email}:{code}".encode(), hashlib.sha256
    ).hexdigest()


def _link(token: str, redirect_uri: str) -> str:
    if redirect_uri.startswith(("http://", "https://")):
        separator = "&" if "?" in redirect_uri else "?"
        return f"{redirect_uri}{separator}{urlencode({'token': token})}"
    # Mail apps don't make cairn-app:// links tappable, so go through this server.
    # Its address comes from settings: a forged Host header must not end up in an email.
    query = urlencode({"token": token, "redirect_uri": redirect_uri})
    base = settings.PUBLIC_API_URL.rstrip("/")
    return f"{base}{settings.API_V1_STR}/auth/email/open?{query}"


def _send(email: str, link: str, code: str) -> None:
    body = (
        f"Your Cairn sign-in code is {code}\n\n"
        f"Or open this link:\n{link}\n\n"
        f"Both work once, for {EXPIRE_MINUTES} minutes. "
        "If you didn't ask for this, you can ignore it.\n"
    )
    if not settings.SMTP_HOST:
        logger.warning(f"SMTP_HOST is not set, so this email was not sent:\n{body}")
        return

    message = EmailMessage()
    message["Subject"] = f"{code} is your Cairn sign-in code"
    message["From"] = settings.EMAIL_FROM
    message["To"] = email
    message.set_content(body)

    tls = ssl.create_default_context()  # Verifies the server, unlike smtplib alone
    implicit_tls = settings.SMTP_PORT == 465
    smtp_class = smtplib.SMTP_SSL if implicit_tls else smtplib.SMTP
    options = {"context": tls} if implicit_tls else {}
    with smtp_class(
        settings.SMTP_HOST, settings.SMTP_PORT, timeout=10, **options
    ) as smtp:
        if not implicit_tls:
            smtp.starttls(context=tls)
        if settings.SMTP_USERNAME:
            smtp.login(settings.SMTP_USERNAME, settings.SMTP_PASSWORD or "")
        smtp.send_message(message)


def start(email: str, redirect_uri: str, session: Session) -> None:
    """Email a link and code. Raises TooManyEmails, or OSError if sending fails."""
    now = datetime.utcnow()
    recent = session.exec(
        select(func.count(EmailLogin.id)).where(
            EmailLogin.email == email, EmailLogin.created_at > now - timedelta(hours=1)
        )
    ).one()
    if recent >= MAX_EMAILS_PER_HOUR:
        raise TooManyEmails

    token = secrets.token_urlsafe(32)
    code = f"{secrets.randbelow(1_000_000):06d}"
    session.add(
        EmailLogin(
            email=email,
            token_hash=_hash_token(token),
            code_hash=_hash_code(email, code),
            created_at=now,
            expires_at=now + timedelta(minutes=EXPIRE_MINUTES),
        )
    )
    session.commit()
    _send(email, _link(token, redirect_uri), code)


def _use(login: EmailLogin, session: Session) -> Optional[str]:
    """Mark as used, in one statement so two requests can't both succeed."""
    used = session.exec(
        update(EmailLogin)
        .where(EmailLogin.id == login.id, EmailLogin.used_at.is_(None))
        .values(used_at=datetime.utcnow())
    )
    session.commit()
    return login.email if used.rowcount == 1 else None


def verify_token(token: str, session: Session) -> Optional[str]:
    """The email address the link was sent to, or None if the link is no good."""
    login = session.exec(
        select(EmailLogin).where(
            EmailLogin.token_hash == _hash_token(token),
            EmailLogin.used_at.is_(None),
            EmailLogin.expires_at > datetime.utcnow(),
        )
    ).first()
    return _use(login, session) if login else None


def verify_code(email: str, code: str, session: Session) -> Optional[str]:
    """Check a typed code against the newest email. Returns the address, or None."""
    login = session.exec(
        select(EmailLogin)
        .where(EmailLogin.email == email)
        .order_by(EmailLogin.created_at.desc())
        .limit(1)
    ).first()
    if not login or login.used_at or login.expires_at <= datetime.utcnow():
        return None

    # Count the attempt before checking it, so parallel guesses can't exceed the cap.
    counted = session.exec(
        update(EmailLogin)
        .where(EmailLogin.id == login.id, EmailLogin.code_attempts < MAX_CODE_ATTEMPTS)
        .values(code_attempts=EmailLogin.code_attempts + 1)
    )
    session.commit()
    if counted.rowcount != 1:
        return None
    if not hmac.compare_digest(login.code_hash, _hash_code(email, code)):
        return None
    return _use(login, session)
