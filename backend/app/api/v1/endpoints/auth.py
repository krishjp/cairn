import logging
import re
from typing import Literal, Optional
from urllib.parse import urlencode

from fastapi import APIRouter, BackgroundTasks, Depends, Form, HTTPException, Request
from fastapi.responses import PlainTextResponse, RedirectResponse
from pydantic import BaseModel, Field, field_validator
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, update
from app.core.client_ip import client_ip
from app.core.db import get_session
from app.models.models import AuthIdentity, User
from app.core.redirects import require_allowed_redirect
from app.core.security import (
    create_access_token,
    create_purpose_token,
    read_purpose_token,
)
from app.api.deps import get_current_user
from app.services import email_login, social_login
from app.services.content_filter import REFUSAL, is_refused
from app.services.accounts import (
    EMAIL_PROVIDER,
    find_user_by_email,
    own_profile,
    unique_username,
)

router = APIRouter()
logger = logging.getLogger(__name__)

NOT_IN_EMAIL = set(',;<>"')
SIGNUP_PURPOSE = "email-signup"
SIGNUP_EXPIRE_MINUTES = 15

Provider = Literal["google", "apple"]


def _normalize_email(value: str) -> str:
    email = value.strip().lower()
    name, _, domain = email.partition("@")
    if (
        len(email) > 254
        or not email.isprintable()
        or any(c.isspace() or c in NOT_IN_EMAIL for c in email)
        or not name
        or "@" in domain
        or "." not in domain
        or "" in domain.split(".")
    ):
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
    connect: Optional[str] = None  # From a "check_email" answer


class EmailSignup(BaseModel):
    signup_token: str
    display_name: str

    @field_validator("display_name")
    @classmethod
    def clean_name(cls, value: str) -> str:
        return " ".join(value.split())


def _signed_in(user: User, session: Session) -> dict:
    return {
        "status": "signed_in",
        "token": create_access_token(subject=str(user.id), version=user.token_version),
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
        token = email_login.start(email, body.redirect_uri, client_ip(request), session)
    except email_login.TooSoon as e:
        raise HTTPException(
            status_code=429,
            detail=f"Please wait {e.seconds} seconds before asking for another email.",
            headers={"Retry-After": str(e.seconds)},
        )
    except email_login.TooManyEmails:
        raise HTTPException(
            status_code=429,
            detail="Too many sign-in emails. Use the link in one already sent, or try again in an hour.",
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

    person = body.connect and social_login.read_connect_token(body.connect, email)
    if person:
        return _come_in(person, session)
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
    """Create the account for a verified address, or for someone Google or Apple knows."""
    claims = read_purpose_token(SIGNUP_PURPOSE, body.signup_token)
    person = None if claims else social_login.read_signup_token(body.signup_token)
    if not claims and not person:
        raise HTTPException(
            status_code=400, detail="This sign-up has expired. Please start again."
        )
    if not 1 <= len(body.display_name) <= 50:
        raise HTTPException(
            status_code=400, detail="Enter a name of up to 50 characters."
        )

    if is_refused(body.display_name):
        raise HTTPException(status_code=400, detail=REFUSAL)

    if person:
        user = social_login.find_user(person, session)
    else:
        user = find_user_by_email(claims["email"], session)
    if user:  # Submitted twice
        return _signed_in(user, session)
    user = User(
        display_name=body.display_name,
        username=unique_username(body.display_name, session),
    )
    session.add(user)
    try:
        session.flush()
        if person:
            social_login.add_identities(person, user, session)
        else:
            session.add(
                AuthIdentity(
                    user_id=user.id, provider=EMAIL_PROVIDER, subject=claims["email"]
                )
            )
        session.commit()
    except IntegrityError:  # Someone took the username or address in the meantime
        session.rollback()
        raise HTTPException(status_code=409, detail="Please try that again.")
    return _signed_in(user, session)


@router.get("/providers")
def sign_in_providers():
    """Which ways to sign in, besides email, are set up."""
    return social_login.available()


def _require(name: str) -> None:
    if not social_login.available()[name]:
        raise HTTPException(
            status_code=503, detail="That way to sign in isn't available right now."
        )


def _come_in(person: social_login.Person, session: Session) -> dict:
    """
    Sign in, or for someone new return a token to finish signing up with. If the
    provider can't say that the email is still theirs, they have to enter a code first.
    """
    user = social_login.find_user(person, session)
    if user:
        return _signed_in(user, session)
    if person.email and person.needs_code:
        return {
            "status": "check_email",
            "email": person.email,
            "connect": social_login.connect_token(person),
        }
    return {
        "status": "new",
        "signup_token": social_login.signup_token(person),
        "name": " ".join((person.name or "").split())[:50],
    }


@router.get("/{provider}/authorize")
def authorize(provider: Provider, redirect_uri: str, challenge: str):
    """The provider's sign-in page, for a browser."""
    _require(provider)
    require_allowed_redirect(redirect_uri)
    if not re.fullmatch(r"[0-9a-f]{64}", challenge):
        raise HTTPException(status_code=400, detail="challenge must be a SHA-256")
    return {"url": social_login.authorize_url(provider, redirect_uri, challenge)}


def _back_to_app(
    provider: str, state: str, code: str, error: str, name: Optional[str] = None
):
    _require(provider)
    asked = social_login.read_state(provider, state)
    if not asked:  # So there is nowhere that is safe to go back to
        return PlainTextResponse(
            "This sign-in has expired. Go back to Ometto and try again.", 400
        )
    if error or not code:
        is_cancelled = error in ("access_denied", "user_cancelled_authorize")
        answer = {"social_error": "cancelled" if is_cancelled else "failed"}
    else:
        try:
            person = social_login.person_from_code(provider, code, asked["nonce"])
            person.name = person.name or name
            answer = {"handoff": social_login.hand_off(person, asked["challenge"])}
        except social_login.SocialLoginError as e:
            logger.error(f"Could not sign in with {provider}: {e}")
            answer = {"social_error": "failed"}
    target = asked["redirect_uri"]
    separator = "&" if "?" in target else "?"
    # 303, so that Apple's form isn't posted again to the app
    return RedirectResponse(f"{target}{separator}{urlencode(answer)}", 303)


@router.get("/google/callback")
def google_callback(state: str = "", code: str = "", error: str = ""):
    return _back_to_app(social_login.GOOGLE, state, code, error)


@router.post("/apple/callback")
def apple_callback(
    state: str = Form(""),
    code: str = Form(""),
    error: str = Form(""),
    user: str = Form(""),
):
    name = social_login.read_apple_name(user)
    return _back_to_app(social_login.APPLE, state, code, error, name)


class SocialFinish(BaseModel):
    handoff: str
    verifier: str


@router.post("/social/finish")
def finish_social_login(
    body: SocialFinish,
    background: BackgroundTasks,
    session: Session = Depends(get_session),
):
    """What the browser came back with, and the secret of the device that sent it."""
    person = social_login.take_handoff(body.handoff, body.verifier)
    if not person:
        raise HTTPException(
            status_code=400, detail="This sign-in has expired. Please try again."
        )
    if person.provider == social_login.APPLE:  # It can be reached again
        background.add_task(social_login.revoke_apple_tokens, session.get_bind())
    return _come_in(person, session)


@router.post("/apple/sheet/start")
def start_apple_sheet():
    """For the iOS app, before it shows Apple's own sheet."""
    _require("apple_native")
    return social_login.start_apple_sheet()


class AppleSheet(BaseModel):
    request: str
    identity_token: str
    authorization_code: str
    # Apple gives it to the app alone, and only the first time
    name: Optional[str] = Field(default=None, max_length=200)


@router.post("/apple/sheet/finish")
def finish_apple_sheet(
    body: AppleSheet,
    background: BackgroundTasks,
    session: Session = Depends(get_session),
):
    _require("apple_native")
    try:
        person = social_login.person_from_apple_sheet(
            body.request, body.identity_token, body.authorization_code
        )
    except social_login.SocialLoginError as e:
        logger.error(f"Could not sign in with apple: {e}")
        raise HTTPException(
            status_code=400, detail="Apple couldn't sign you in. Please try again."
        )
    person.name = body.name
    background.add_task(social_login.revoke_apple_tokens, session.get_bind())
    return _come_in(person, session)


@router.post("/sign-out-everywhere", status_code=204)
def sign_out_everywhere(
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user),
):
    """Retire every sign-in token issued so far, including the one used here."""
    session.exec(
        update(User)
        .where(User.id == current_user.id)
        .values(token_version=User.token_version + 1)
    )
    session.commit()
