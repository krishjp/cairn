"""Passwordless sign-in: an email with a one-time link and a one-time code."""

import hashlib
import hmac
import logging
import math
import secrets
import smtplib
import ssl
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta
from email.message import EmailMessage
from html import escape
from typing import Optional
from urllib.parse import urlencode

from sqlalchemy import delete, update
from sqlmodel import Session, func, select

from app.core.config import settings
from app.core.security import create_purpose_token, read_purpose_token
from app.models.models import EmailLogin
from app.services.accounts import find_user_by_email

logger = logging.getLogger(__name__)

# Codes are short enough to guess, so they expire sooner than links
CODE_MINUTES = 5
LINK_MINUTES = 15
MAX_CODE_ATTEMPTS = 5

# Between two emails to one address from one network
RESEND_SECONDS = 15
# Nobody should be able to use up someone else's sign-ins, so the hourly limit on an
# address is for each network that asks. Past what an address gets in all, a network
# that hasn't asked yet still gets one, which keeps its owner able to sign in. The
# ceiling stops an inbox being flooded from very many networks.
MAX_EMAILS_PER_REQUESTER_HOUR = 5
MAX_EMAILS_PER_HOUR = 10
EMAIL_CEILING_PER_HOUR = 30
# Once out of guesses, an address can still use the link, so nobody can lock someone
# else out by guessing.
MAX_WRONG_CODES_PER_DAY = 10
# Limits per network address, against someone trying many email addresses
MAX_EMAILS_PER_IP_HOUR = 20
MAX_WRONG_CODES_PER_IP_HOUR = 20

KEEP_HOURS = 48  # Longer than any limit above looks back

REQUEST_PURPOSE = "email-request"


class TooManyEmails(Exception):
    pass


class TooSoon(Exception):
    def __init__(self, seconds: int):
        self.seconds = seconds


class TooManyGuesses(Exception):
    pass


class EmailUnavailable(Exception):
    """No mail server is configured, and this isn't development."""


@dataclass
class LinkLogin:
    email: str
    # False until the person confirms, when the link was opened somewhere other than
    # where it was asked for. Someone may have sent them their own link.
    done: bool


def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _keyed_hash(value: str) -> str:
    """For values with few possibilities, which a plain hash wouldn't hide."""
    return hmac.new(
        settings.SECRET_KEY.encode(), value.encode(), hashlib.sha256
    ).hexdigest()


def _hash_code(email: str, code: str) -> str:
    return _keyed_hash(f"{email}:{code}")


def _lock(session: Session, *keys: str) -> None:
    """Hold others with the same keys until commit, so parallel requests can't beat a limit."""
    for key in sorted(keys):
        session.exec(select(func.pg_advisory_xact_lock(func.hashtextextended(key, 0))))


def _link(token: str, redirect_uri: str) -> str:
    if redirect_uri.startswith(("http://", "https://")):
        separator = "&" if "?" in redirect_uri else "?"
        return f"{redirect_uri}{separator}{urlencode({'token': token})}"
    # Mail apps don't make cairn-app:// links tappable, so go through this server.
    # Its address comes from settings: a forged Host header must not end up in an email.
    query = urlencode({"token": token, "redirect_uri": redirect_uri})
    base = settings.PUBLIC_API_URL.rstrip("/")
    return f"{base}{settings.API_V1_STR}/auth/email/open?{query}"


def _html(link: str, code: str) -> str:
    """The same email with the link as a button. Mail apps need the styles inline."""
    text = "font-family:-apple-system,Segoe UI,Roboto,sans-serif;font-size:16px;line-height:1.5;color:#1b1f1b"
    button = (
        "display:inline-block;padding:14px 28px;border-radius:8px;background:#2e7d32;"
        "color:#ffffff;font-weight:600;text-decoration:none"
    )
    return (
        f'<!doctype html><html><body style="{text}">'
        "<p>Your Ometto sign-in code is</p>"
        f'<p style="font-size:30px;font-weight:700;letter-spacing:4px">{code}</p>'
        f'<p><a href="{escape(link)}" style="{button}">Sign in to Ometto</a></p>'
        f"<p>The code lasts {CODE_MINUTES} minutes and the button {LINK_MINUTES}. "
        "Only one of them can be used, once.</p>"
        "<p>Never give this code or email to anyone. Ometto will never ask for it. "
        "If you didn't ask to sign in, you can ignore this email.</p>"
        "</body></html>"
    )


def _send(email: str, link: str, code: str) -> None:
    body = (
        f"Your Ometto sign-in code is {code}\n\n"
        f"Or open this link:\n{link}\n\n"
        f"The code lasts {CODE_MINUTES} minutes and the link {LINK_MINUTES}. "
        "Only one of them can be used, once.\n\n"
        "Never give this code or link to anyone. Ometto will never ask for it. "
        "If you didn't ask to sign in, you can ignore this email.\n"
    )
    if not settings.SMTP_HOST:
        logger.warning(f"SMTP_HOST is not set, so this email was not sent:\n{body}")
        return

    message = EmailMessage()
    message["Subject"] = f"{code} is your Ometto sign-in code"
    message["From"] = settings.EMAIL_FROM
    message["To"] = email
    message.set_content(body)  # For mail apps that show only text
    message.add_alternative(_html(link, code), subtype="html")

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


def _review_code(email: str, session: Session) -> Optional[str]:
    """The fixed code, if this is the store reviewer's address."""
    address = (settings.REVIEW_EMAIL or "").strip().lower()
    if not settings.REVIEW_CODE or email != address:
        return None
    user = find_user_by_email(email, session)
    # A code that doesn't change must never open an admin's account
    return None if user and user.is_admin else settings.REVIEW_CODE


def start(email: str, redirect_uri: str, ip: str, session: Session) -> str:
    """
    Email a link and code, except to the store reviewer. Returns a token that ties the code to whoever asked for it.
    Raises TooSoon, TooManyEmails, EmailUnavailable, or OSError if sending fails.
    """
    review_code = _review_code(email, session)
    if not review_code and not settings.SMTP_HOST and not settings.is_development:
        raise EmailUnavailable

    now = datetime.utcnow()
    ip_hash = _keyed_hash(f"ip:{ip}")
    _lock(session, email, ip_hash)
    session.exec(
        delete(EmailLogin).where(
            EmailLogin.created_at < now - timedelta(hours=KEEP_HOURS)
        )
    )
    hour_ago = now - timedelta(hours=1)
    mine, latest = session.exec(
        select(func.count(EmailLogin.id), func.max(EmailLogin.created_at)).where(
            EmailLogin.email == email,
            EmailLogin.ip_hash == ip_hash,
            EmailLogin.created_at > hour_ago,
        )
    ).one()
    wait = RESEND_SECONDS - (now - latest).total_seconds() if latest else 0
    if wait > 0:
        session.commit()  # Releases the lock
        raise TooSoon(math.ceil(wait))
    to_address, from_network = (
        session.exec(
            select(func.count(EmailLogin.id)).where(
                match, EmailLogin.created_at > hour_ago
            )
        ).one()
        for match in (EmailLogin.email == email, EmailLogin.ip_hash == ip_hash)
    )
    if (
        mine >= MAX_EMAILS_PER_REQUESTER_HOUR
        or from_network >= MAX_EMAILS_PER_IP_HOUR
        or to_address >= EMAIL_CEILING_PER_HOUR
        or (to_address >= MAX_EMAILS_PER_HOUR and mine)
    ):
        session.commit()
        raise TooManyEmails

    token = secrets.token_urlsafe(32)
    code = review_code or f"{secrets.randbelow(1_000_000):06d}"
    login = EmailLogin(
        email=email,
        token_hash=_hash_token(token),
        code_hash=_hash_code(email, code),
        ip_hash=ip_hash,
        created_at=now,
        expires_at=now + timedelta(minutes=LINK_MINUTES),
    )
    session.add(login)
    session.commit()
    request = create_purpose_token(REQUEST_PURPOSE, {"id": str(login.id)}, LINK_MINUTES)
    if not review_code:
        _send(email, _link(token, redirect_uri), code)
    return request


def _use(login: EmailLogin, session: Session) -> Optional[str]:
    """Mark as used, in one statement so two requests can't both succeed."""
    email = login.email
    used = session.exec(
        update(EmailLogin)
        .where(EmailLogin.id == login.id, EmailLogin.used_at.is_(None))
        .values(used_at=datetime.utcnow())
    )
    session.commit()
    return email if used.rowcount == 1 else None


def _requested_id(request: Optional[str]) -> Optional[uuid.UUID]:
    claims = read_purpose_token(REQUEST_PURPOSE, request) if request else None
    return uuid.UUID(claims["id"]) if claims else None


def verify_token(
    token: str, request: Optional[str], confirmed: bool, session: Session
) -> Optional[LinkLogin]:
    """Check a link's token. Returns None if the link is no good."""
    login = session.exec(
        select(EmailLogin).where(
            EmailLogin.token_hash == _hash_token(token),
            EmailLogin.used_at.is_(None),
            EmailLogin.expires_at > datetime.utcnow(),
        )
    ).first()
    if not login:
        return None
    if not confirmed and _requested_id(request) != login.id:
        return LinkLogin(login.email, done=False)
    email = _use(login, session)
    return LinkLogin(email, done=True) if email else None


def verify_code(request: str, code: str, session: Session) -> Optional[str]:
    """
    Check a typed code against the email this request sent. Returns the address, or
    None. Raises TooManyGuesses when only the link will do.
    """
    login_id = _requested_id(request)
    login = session.get(EmailLogin, login_id) if login_id else None
    if not login:
        return None

    now = datetime.utcnow()
    _lock(session, login.email, login.ip_hash or "")
    session.refresh(login)
    if login.used_at or login.created_at <= now - timedelta(minutes=CODE_MINUTES):
        session.commit()
        return None
    for match, since, limit in (
        (EmailLogin.email == login.email, timedelta(days=1), MAX_WRONG_CODES_PER_DAY),
        (
            EmailLogin.ip_hash == login.ip_hash,
            timedelta(hours=1),
            MAX_WRONG_CODES_PER_IP_HOUR,
        ),
    ):
        wrong = session.exec(
            select(func.coalesce(func.sum(EmailLogin.code_attempts), 0)).where(
                match, EmailLogin.created_at > now - since
            )
        ).one()
        if wrong >= limit:
            session.commit()
            raise TooManyGuesses
    if login.code_attempts >= MAX_CODE_ATTEMPTS:
        session.commit()
        return None

    if not hmac.compare_digest(login.code_hash, _hash_code(login.email, code)):
        login.code_attempts += 1
        session.add(login)
        session.commit()
        return None
    return _use(login, session)
