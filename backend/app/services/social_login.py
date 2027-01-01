"""Signing in with Google or Apple, by OpenID Connect."""

import hashlib
import hmac
import json
import logging
import secrets
import time
from dataclasses import asdict, dataclass
from typing import Optional
from urllib.parse import urlencode

import requests
from jose import JWTError, jwt
from sqlalchemy.exc import IntegrityError
from sqlalchemy.dialects.postgresql import insert
from sqlmodel import Session, delete, select

from app.core.config import settings
from app.core.secret_text import seal, unseal
from app.core.security import create_purpose_token, read_purpose_token
from app.models.models import AppleToken, AuthIdentity, User
from app.services.accounts import EMAIL_PROVIDER, find_user_by_email

logger = logging.getLogger(__name__)

GOOGLE = "google"
APPLE = "apple"

AUTHORIZE_URLS = {
    GOOGLE: "https://accounts.google.com/o/oauth2/v2/auth",
    APPLE: "https://appleid.apple.com/auth/authorize",
}
TOKEN_URLS = {
    GOOGLE: "https://oauth2.googleapis.com/token",
    APPLE: "https://appleid.apple.com/auth/token",
}
KEY_URLS = {
    GOOGLE: "https://www.googleapis.com/oauth2/v3/certs",
    APPLE: "https://appleid.apple.com/auth/keys",
}
ISSUERS = {
    GOOGLE: ("https://accounts.google.com", "accounts.google.com"),
    APPLE: ("https://appleid.apple.com",),
}
APPLE_AUDIENCE = "https://appleid.apple.com"
APPLE_REVOKE_URL = "https://appleid.apple.com/auth/revoke"

TIMEOUT = 10
STATE_PURPOSE = "social-state"
NONCE_PURPOSE = "apple-nonce"
HANDOFF_PURPOSE = "social-handoff"
SIGNUP_PURPOSE = "social-signup"
CONNECT_PURPOSE = "social-connect"
STATE_MINUTES = 15  # For choosing an account and typing a password
HANDOFF_MINUTES = 5
SIGNUP_MINUTES = 15
# An hour of asking for new emails, and then as long as the link in the last one
CONNECT_MINUTES = 60 + 15
KEYS_LAST_SECONDS = 3600
KEYS_WAIT_SECONDS = 60  # Between two looks for a key that wasn't there


class SocialLoginError(Exception):
    """The provider's answer can't be trusted, or there was none."""


@dataclass
class Person:
    """Who the provider says this is. `email` is only set if it has verified it."""

    provider: str
    subject: str
    email: Optional[str] = None
    # One that Apple made up, which passes mail on to the real one
    is_relay: bool = False
    # Verified once, but the address may have changed hands since
    needs_code: bool = False
    name: Optional[str] = None
    refresh_token: Optional[str] = None
    client_id: Optional[str] = None


def _has_apple_key() -> bool:
    return bool(
        settings.APPLE_TEAM_ID and settings.APPLE_KEY_ID and settings.APPLE_PRIVATE_KEY
    )


def available() -> dict:
    """What the sign-in screen can offer. Apple's own sheet on iOS needs no website id."""
    return {
        "google": bool(settings.GOOGLE_CLIENT_ID and settings.GOOGLE_CLIENT_SECRET),
        "apple": _has_apple_key() and bool(settings.APPLE_SERVICES_ID),
        "apple_native": _has_apple_key() and bool(settings.APPLE_BUNDLE_ID),
    }


def _callback_url(provider: str) -> str:
    base = settings.PUBLIC_API_URL.rstrip("/")
    return f"{base}{settings.API_V1_STR}/auth/{provider}/callback"


def _web_client_id(provider: str) -> str:
    return (
        settings.GOOGLE_CLIENT_ID if provider == GOOGLE else settings.APPLE_SERVICES_ID
    )


def _client_secret(provider: str, client_id: str) -> str:
    """Apple's is a short-lived token that we sign ourselves."""
    if provider == GOOGLE:
        return settings.GOOGLE_CLIENT_SECRET
    now = int(time.time())
    return jwt.encode(
        {
            "iss": settings.APPLE_TEAM_ID,
            "iat": now,
            "exp": now + 300,
            "aud": APPLE_AUDIENCE,
            "sub": client_id,
        },
        # Settings files hold it on one line
        settings.APPLE_PRIVATE_KEY.replace("\\n", "\n"),
        algorithm="ES256",
        headers={"kid": settings.APPLE_KEY_ID},
    )


def authorize_url(provider: str, redirect_uri: str, challenge: str) -> str:
    """
    Where the browser goes. `challenge` is the SHA-256 of a secret that stays on the
    device that asked, so that only it can use what comes back.
    """
    nonce = secrets.token_urlsafe(24)
    state = create_purpose_token(
        STATE_PURPOSE,
        {
            "provider": provider,
            "redirect_uri": redirect_uri,
            "challenge": challenge,
            "nonce": nonce,
        },
        STATE_MINUTES,
    )
    query = {
        "client_id": _web_client_id(provider),
        "redirect_uri": _callback_url(provider),
        "response_type": "code",
        "state": state,
        "nonce": nonce,
    }
    if provider == GOOGLE:
        query |= {"scope": "openid email profile", "prompt": "select_account"}
    else:  # Apple gives the name and email only by a form
        query |= {"scope": "name email", "response_mode": "form_post"}
    return f"{AUTHORIZE_URLS[provider]}?{urlencode(query)}"


def read_state(provider: str, state: str) -> Optional[dict]:
    claims = read_purpose_token(STATE_PURPOSE, state)
    return claims if claims and claims["provider"] == provider else None


_keys: dict[str, tuple[float, list]] = {}


def _signing_key(provider: str, kid: Optional[str]) -> dict:
    fetched_at, keys = _keys.get(provider, (float("-inf"), []))
    age = time.monotonic() - fetched_at
    found = next((key for key in keys if key.get("kid") == kid), None)
    if age > KEYS_LAST_SECONDS or (not found and age > KEYS_WAIT_SECONDS):
        try:
            res = requests.get(KEY_URLS[provider], timeout=TIMEOUT)
            res.raise_for_status()
            keys = res.json()["keys"]
        except (requests.RequestException, ValueError, KeyError) as e:
            raise SocialLoginError(f"no signing keys: {type(e).__name__}")
        _keys[provider] = (time.monotonic(), keys)
        found = next((key for key in keys if key.get("kid") == kid), None)
    if not found:
        raise SocialLoginError("signed with an unknown key")
    return found


def _google_runs_mail(email: str, claims: dict) -> bool:
    """
    Google answers for who has an address now only if the mailbox is its own. Anyone
    can have a Google account with another address, and keeps it after losing that.
    https://developers.google.com/identity/gsi/web/guides/verify-google-id-token
    """
    return email.endswith("@gmail.com") or bool(claims.get("hd"))


def read_id_token(provider: str, token: str, client_id: str, nonce: str) -> Person:
    try:
        kid = jwt.get_unverified_header(token).get("kid")
        claims = jwt.decode(
            token,
            _signing_key(provider, kid),
            algorithms=["RS256"],
            audience=client_id,
            issuer=ISSUERS[provider],
            # It is for an access token, which isn't used
            options={
                "verify_at_hash": False,
                "require_exp": True,
                "require_sub": True,
                "require_aud": True,
                "require_iss": True,
            },
        )
    except JWTError as e:
        raise SocialLoginError(f"bad identity token: {e}")
    if not hmac.compare_digest(str(claims.get("nonce", "")), nonce):
        raise SocialLoginError("the identity token is for another sign-in")
    # Apple has sent these both as booleans and as text
    is_verified = claims.get("email_verified") in (True, "true")
    email = str(claims.get("email") or "").strip().lower()
    return Person(
        provider=provider,
        subject=claims["sub"],
        email=email if is_verified and email else None,
        needs_code=provider == GOOGLE and not _google_runs_mail(email, claims),
        is_relay=claims.get("is_private_email") in (True, "true")
        or email.endswith("@privaterelay.appleid.com"),
        name=claims.get("name"),
    )


def _exchange(provider: str, code: str, client_id: str, **extra) -> dict:
    """Trade the one-time code for tokens, which proves the code was real and unused."""
    try:
        res = requests.post(
            TOKEN_URLS[provider],
            data={
                "grant_type": "authorization_code",
                "code": code,
                "client_id": client_id,
                "client_secret": _client_secret(provider, client_id),
                **extra,
            },
            timeout=TIMEOUT,
        )
        tokens = res.json()
    except (requests.RequestException, ValueError, JWTError) as e:
        raise SocialLoginError(f"no answer to the code: {type(e).__name__}")
    if not res.ok or not isinstance(tokens, dict) or "id_token" not in tokens:
        problem = tokens.get("error") if isinstance(tokens, dict) else None
        raise SocialLoginError(f"the code was refused: {problem}")
    return tokens


def _keep_apple_token(person: Person, tokens: dict, client_id: str) -> None:
    """Apple wants it back when the account is deleted. Google's is not kept."""
    if person.provider == APPLE and tokens.get("refresh_token"):
        person.refresh_token = tokens["refresh_token"]
        person.client_id = client_id


def person_from_code(provider: str, code: str, nonce: str) -> Person:
    """Finish a sign-in that went through the browser."""
    client_id = _web_client_id(provider)
    tokens = _exchange(provider, code, client_id, redirect_uri=_callback_url(provider))
    person = read_id_token(provider, tokens["id_token"], client_id, nonce)
    _keep_apple_token(person, tokens, client_id)
    return person


def read_apple_name(user: str) -> Optional[str]:
    """
    Apple's website sends the name beside the code, and only the first time. Nobody
    vouches for it, so it is no more than a suggestion for the name to go by.
    """
    try:
        name = json.loads(user)["name"]
        parts = (name.get("firstName"), name.get("lastName"))
    except (ValueError, KeyError, TypeError, AttributeError, RecursionError):
        return None
    return " ".join(p for p in parts if isinstance(p, str) and p)[:200] or None


def start_apple_sheet() -> dict:
    nonce = secrets.token_urlsafe(24)
    request = create_purpose_token(NONCE_PURPOSE, {"nonce": nonce}, STATE_MINUTES)
    return {"nonce": nonce, "request": request}


def person_from_apple_sheet(request: str, identity_token: str, code: str) -> Person:
    """Finish a sign-in with the sheet that iOS shows itself."""
    asked = read_purpose_token(NONCE_PURPOSE, request)
    if not asked:
        raise SocialLoginError("the sign-in expired")
    client_id = settings.APPLE_BUNDLE_ID
    person = read_id_token(APPLE, identity_token, client_id, asked["nonce"])
    tokens = _exchange(APPLE, code, client_id)
    try:
        # Straight from Apple, in answer to our own request
        same = jwt.get_unverified_claims(tokens["id_token"]).get("sub")
    except JWTError:
        same = None
    if same != person.subject:
        raise SocialLoginError("the code is for someone else")
    _keep_apple_token(person, tokens, client_id)
    return person


def hand_off(person: Person, challenge: str) -> str:
    """The person, encrypted, to go back to the app in an address."""
    return seal(HANDOFF_PURPOSE, {"person": asdict(person), "challenge": challenge})


def take_handoff(handoff: str, verifier: str) -> Optional[Person]:
    """None unless this is the device that asked, and it isn't too late."""
    data = unseal(HANDOFF_PURPOSE, handoff, HANDOFF_MINUTES)
    made = hashlib.sha256(verifier.encode()).hexdigest()
    if not data or not hmac.compare_digest(made, data["challenge"]):
        return None
    return Person(**data["person"])


def signup_token(person: Person) -> str:
    return seal(SIGNUP_PURPOSE, asdict(person))


def read_signup_token(token: str) -> Optional[Person]:
    data = unseal(SIGNUP_PURPOSE, token, SIGNUP_MINUTES)
    return Person(**data) if data else None


def connect_token(person: Person) -> str:
    """To send along with the code that proves the email is theirs."""
    return seal(CONNECT_PURPOSE, asdict(person))


def read_connect_token(token: str, email: str) -> Optional[Person]:
    """The person, now that they have shown that `email` is theirs."""
    data = unseal(CONNECT_PURPOSE, token, CONNECT_MINUTES)
    if not data or data["email"] != email:
        return None
    return Person(**{**data, "needs_code": False})


def _add_identity(person: Person, user_id, session: Session) -> None:
    session.add(
        AuthIdentity(user_id=user_id, provider=person.provider, subject=person.subject)
    )


def _store_apple_token(person: Person, user_id, session: Session) -> None:
    if not person.refresh_token:
        return
    values = {"refresh_token": person.refresh_token}
    row = AppleToken(
        user_id=user_id, subject=person.subject, client_id=person.client_id, **values
    )
    session.exec(
        insert(AppleToken)
        .values(**row.model_dump())
        .on_conflict_do_update(constraint="uq_apple_tokens_client", set_=values)
    )


def _known(person: Person, session: Session) -> Optional[AuthIdentity]:
    return session.exec(
        select(AuthIdentity).where(
            AuthIdentity.provider == person.provider,
            AuthIdentity.subject == person.subject,
        )
    ).first()


def find_user(person: Person, session: Session) -> Optional[User]:
    """
    Their account. One with the same email is theirs too, since both Ometto and the
    provider have checked that address, so the provider becomes another way into it.
    Unless it still needs a code: then only an account they used it for before.
    """
    known = _known(person, session)
    if not known and person.email and not person.needs_code:
        user = find_user_by_email(person.email, session)
        if user:
            user_id = user.id
            _add_identity(person, user_id, session)
            try:
                session.flush()
                _store_apple_token(person, user_id, session)
                session.commit()
                return session.get(User, user_id)
            except IntegrityError:  # The same sign-in, sent twice
                session.rollback()
                known = _known(person, session)
    if not known:
        return None
    user_id = known.user_id
    _store_apple_token(person, user_id, session)
    session.commit()
    return session.get(User, user_id)


def add_identities(person: Person, user: User, session: Session) -> None:
    """For a new account. The email works for signing in as well, unless it's a relay."""
    _add_identity(person, user.id, session)
    session.flush()
    _store_apple_token(person, user.id, session)
    if person.email and not person.is_relay:
        session.add(
            AuthIdentity(user_id=user.id, provider=EMAIL_PROVIDER, subject=person.email)
        )


def _revoke(client_id: str, token: str, wait: float) -> bool:
    problem = None
    for attempt in range(3):
        if attempt:
            time.sleep(wait)
        try:
            res = requests.post(
                APPLE_REVOKE_URL,
                data={
                    "client_id": client_id,
                    "client_secret": _client_secret(APPLE, client_id),
                    "token": token,
                    "token_type_hint": "refresh_token",
                },
                timeout=TIMEOUT,
            )
            if res.ok:
                return True
            problem = str(res.status_code)
        except Exception as e:  # Such as the key having been taken out of the settings
            problem = type(e).__name__
    logger.error(f"Apple didn't end its access to a deleted account: {problem}")
    return False


def revoke_apple_tokens(bind, wait: float = 2) -> None:
    """
    End Apple's access to deleted accounts, which Apple asks for. Those it didn't answer
    for stay, and are tried again after the next deletion or sign-in with Apple.
    """
    with Session(bind) as session:
        rows = session.exec(
            select(AppleToken.id, AppleToken.client_id, AppleToken.refresh_token).where(
                AppleToken.user_id.is_(None)
            )
        ).all()
        session.commit()  # Nothing is held while Apple answers
        for id, client_id, token in rows:
            if _revoke(client_id, token, wait):
                session.exec(delete(AppleToken).where(AppleToken.id == id))
                session.commit()
