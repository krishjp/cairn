import ipaddress
import logging
import re
from typing import Optional
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, field_validator
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, select
from app.core.config import settings
from app.core.db import get_session
from app.models.models import AuthIdentity, User
from app.core.redirects import require_allowed_redirect
from app.core.security import (
    create_access_token,
    create_purpose_token,
    read_purpose_token,
)
from app.api.deps import get_current_admin_user
from app.services import email_login
from app.services.accounts import (
    EMAIL_PROVIDER,
    find_user_by_email,
    own_profile,
    unique_username,
)

router = APIRouter()
logger = logging.getLogger(__name__)

EMAIL_PATTERN = re.compile(r"[^@\s,;<>\"]+@[^@\s,;<>\"]+\.[^@\s,;<>\"]+")
SIGNUP_PURPOSE = "email-signup"
SIGNUP_EXPIRE_MINUTES = 15


def _normalize_email(value: str) -> str:
    email = value.strip().lower()
    if len(email) > 254 or not email.isprintable() or not EMAIL_PATTERN.fullmatch(email):
        raise ValueError("not an email address")
    return email


class EmailStart(BaseModel):
    email: str
    redirect_uri: str = "cairn-app://auth/email"


class EmailVerify(BaseModel):
    """Either the token from the link, or the code. `request` came from /email/start."""

    request: Optional[str] = None
    token: Optional[str] = None
    code: Optional[str] = None
    confirmed: bool = False  # The person agreed to a "confirm" answer


class EmailSignup(BaseModel):
    signup_token: str
    display_name: str

    @field_validator("display_name")
    @classmethod
    def clean_name(cls, value: str) -> str:
        return " ".join(value.split())


def _client_ip(request: Request) -> str:
    """The visitor's address, with IPv6 cut to the block one customer usually gets."""
    address = request.client.host if request.client else ""
    if settings.CLIENT_IP_HEADER:
        # If proxies add to a list, only the last entry comes from ours
        forwarded = request.headers.get(settings.CLIENT_IP_HEADER, "")
        address = forwarded.split(",")[-1].strip() or address
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        return address
    if ip.version == 6 and ip.ipv4_mapped:
        return str(ip.ipv4_mapped)
    if ip.version == 6:
        return str(ipaddress.ip_network((ip, 64), strict=False))
    return str(ip)


def _signed_in(user: User, session: Session) -> dict:
    return {
        "status": "signed_in",
        "token": create_access_token(subject=str(user.id)),
        "user": own_profile(user, session),
    }


@router.post("/email/start")
def start_email_login(
    body: EmailStart, request: Request, session: Session = Depends(get_session)
):
    """Email a sign-in link and code. The answer is the same for new and known addresses."""
    require_allowed_redirect(body.redirect_uri)
    try:
        email = _normalize_email(body.email)
    except ValueError:
        raise HTTPException(status_code=400, detail="Enter a valid email address.")
    try:
        token = email_login.start(
            email, body.redirect_uri, _client_ip(request), session
        )
    except email_login.TooManyEmails:
        raise HTTPException(
            status_code=429,
            detail="Too many sign-in emails. Please try again in an hour.",
        )
    except email_login.EmailUnavailable:
        logger.error("SMTP_HOST is not set, so nobody can sign in by email")
        raise HTTPException(
            status_code=503, detail="Email sign-in isn't available right now."
        )
    except OSError as e:  # Includes every smtplib error
        logger.error(f"Could not send a sign-in email: {e}")
        raise HTTPException(
            status_code=502, detail="We couldn't send that email. Please try again."
        )
    return {"status": "sent", "request": token}


@router.get("/email/open")
def open_email_link(token: str, redirect_uri: str):
    """Pass an emailed link on to the app, which then verifies the token itself."""
    require_allowed_redirect(redirect_uri)
    separator = "&" if "?" in redirect_uri else "?"
    return RedirectResponse(
        url=f"{redirect_uri}{separator}{urlencode({'token': token})}"
    )


@router.post("/email/verify")
def verify_email_login(body: EmailVerify, session: Session = Depends(get_session)):
    """
    Sign in, or for a new address return a token to finish signing up with.
    A link opened somewhere other than where it was asked for answers "confirm" first.
    """
    if body.token:
        link = email_login.verify_token(
            body.token, body.request, body.confirmed, session
        )
        if link and not link.done:
            return {"status": "confirm", "email": link.email}
        email = link.email if link else None
        problem = "This link has expired or was already used."
    else:
        try:
            email = email_login.verify_code(
                body.request or "", (body.code or "").strip(), session
            )
        except email_login.TooManyGuesses:
            raise HTTPException(
                status_code=429,
                detail="Too many wrong codes. Please use the link in the email instead.",
            )
        problem = "That code is wrong or has expired."
    if not email:
        raise HTTPException(status_code=400, detail=problem)

    user = find_user_by_email(email, session)
    if user:
        return _signed_in(user, session)
    return {
        "status": "new",
        "signup_token": create_purpose_token(
            SIGNUP_PURPOSE, {"email": email}, SIGNUP_EXPIRE_MINUTES
        ),
    }


@router.post("/email/signup")
def finish_email_signup(body: EmailSignup, session: Session = Depends(get_session)):
    """Create the account for a verified address."""
    claims = read_purpose_token(SIGNUP_PURPOSE, body.signup_token)
    if not claims:
        raise HTTPException(
            status_code=400, detail="This sign-up has expired. Please start again."
        )
    if not 1 <= len(body.display_name) <= 50:
        raise HTTPException(
            status_code=400, detail="Enter a name of up to 50 characters."
        )

    email = claims["email"]
    user = find_user_by_email(email, session)
    if user:  # Submitted twice
        return _signed_in(user, session)
    user = User(
        display_name=body.display_name,
        username=unique_username(body.display_name, session),
    )
    session.add(user)
    try:
        session.flush()
        session.add(
            AuthIdentity(user_id=user.id, provider=EMAIL_PROVIDER, subject=email)
        )
        session.commit()
    except IntegrityError:  # Someone took the username or address in the meantime
        session.rollback()
        raise HTTPException(status_code=409, detail="Please try that again.")
    return _signed_in(user, session)


@router.post("/mock-login")
async def mock_login(
    display_name: str,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_admin_user)
):
    """
    Mock login for development/testing.
    Creates a user if it doesn't exist and returns a JWT token.
    'display_name' is used as the username.
    """
    uname = display_name.lower().replace(" ", "")
    if uname.startswith("@"):
        uname = uname[1:]

    # Try to find user by username
    stmt = select(User).where(User.username == uname)
    user = session.exec(stmt).first()
    
    if not user:
        user = User(display_name=display_name, username=uname)
        session.add(user)
        session.commit()
        session.refresh(user)
    
    access_token = create_access_token(subject=str(user.id))
    return {
        "status": "success",
        "token": access_token,
        "user": own_profile(user, session),
    }
