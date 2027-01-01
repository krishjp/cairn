"""Google and Apple are played by this file, with real keys and signatures."""

import base64
import hashlib
import time
import uuid
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit

import pytest
import requests
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec, rsa
from jose import jwk, jwt
from sqlalchemy import text
from sqlmodel import Session, select

from app.api.deps import get_current_admin_user, get_current_user
from app.core import secret_text
from app.core.config import settings
from app.main import app
from app.models.models import AppleToken, AuthIdentity, Report, User
from app.services import email_login, social_login
from tests.test_email_login import (
    auth,
    request_of,
    sign_up,
    start,
    token_of,
    verify,
)

API = "/api/v1/auth"
APP_URL = "cairn-app://auth/email"
VERIFIER = "the-secret-of-this-device"
GOOGLE_ID = "google-client"
BUNDLE = "com.krishjp.cairn"
SERVICES = "com.krishjp.ometto.web"


def _pem(key) -> str:
    return key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    ).decode()


RSA_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
OTHER_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
APPLE_KEY = ec.generate_private_key(ec.SECP256R1())


def sha(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


class Answer(SimpleNamespace):
    @property
    def ok(self):
        return self.status_code < 400

    def json(self):
        return self.body

    def raise_for_status(self):
        if not self.ok:
            raise requests.HTTPError(str(self.status_code))


class Provider:
    """Both companies. Codes work once, and only with the right client and address."""

    def __init__(self):
        self.codes = {}
        self.made = 0
        self.revoked = []
        self.revoke_status = 200
        self.is_down = False
        self.key_fetches = 0

    def token(
        self, provider, client_id, asked_nonce, /, key=RSA_KEY, kid="one", **claims
    ):
        issuer = social_login.ISSUERS[provider][0]
        claims = {
            "iss": issuer,
            "aud": client_id,
            "exp": int(time.time()) + 600,
            "sub": f"{provider}-ada",
            "email": "ada@example.com",
            "email_verified": True,
            # A Workspace address, so Google runs the mailbox
            "hd": "example.com" if provider == "google" else None,
            "nonce": asked_nonce,
            "at_hash": "of-the-access-token",  # As in Google's
            **claims,
        }
        claims = {k: v for k, v in claims.items() if v is not None}
        return jwt.encode(claims, _pem(key), "RS256", headers={"kid": kid})

    def code(self, client_id, id_token, redirect_uri=None):
        self.made += 1
        code = f"code-{self.made}"
        self.codes[code] = (client_id, redirect_uri, id_token)
        return code

    def get(self, url, timeout):
        if self.is_down:
            raise requests.ConnectionError
        assert url in social_login.KEY_URLS.values()
        self.key_fetches += 1
        public = jwk.construct(
            RSA_KEY.public_key()
            .public_bytes(
                serialization.Encoding.PEM,
                serialization.PublicFormat.SubjectPublicKeyInfo,
            )
            .decode(),
            "RS256",
        ).to_dict()
        public = {
            k: v.decode() if isinstance(v, bytes) else v for k, v in public.items()
        }
        return Answer(status_code=200, body={"keys": [{**public, "kid": "one"}]})

    def _check_secret(self, url, data):
        if "google" in url:
            assert data["client_secret"] == "google-secret"
            return
        secret = jwt.decode(
            data["client_secret"],
            APPLE_KEY.public_key()
            .public_bytes(
                serialization.Encoding.PEM,
                serialization.PublicFormat.SubjectPublicKeyInfo,
            )
            .decode(),
            algorithms=["ES256"],
            audience="https://appleid.apple.com",
        )
        assert secret["iss"] == "TEAM" and secret["sub"] == data["client_id"]
        assert jwt.get_unverified_header(data["client_secret"])["kid"] == "KEY"

    def post(self, url, data, timeout):
        if self.is_down:
            raise requests.ConnectionError
        self._check_secret(url, data)
        if url == social_login.APPLE_REVOKE_URL:
            self.revoked.append((data["client_id"], data["token"]))
            return Answer(status_code=self.revoke_status, body=None)
        client_id, redirect_uri, id_token = self.codes.pop(
            data["code"], (None, None, None)
        )
        if client_id != data["client_id"] or redirect_uri != data.get("redirect_uri"):
            return Answer(status_code=400, body={"error": "invalid_grant"})
        return Answer(
            status_code=200,
            body={"id_token": id_token, "refresh_token": f"refresh-{data['code']}"},
        )


@pytest.fixture(autouse=True)
def provider(monkeypatch):
    fake = Provider()
    monkeypatch.setattr(social_login.requests, "get", fake.get)
    monkeypatch.setattr(social_login.requests, "post", fake.post)
    monkeypatch.setattr(social_login, "_keys", {})
    for name, value in {
        "GOOGLE_CLIENT_ID": GOOGLE_ID,
        "GOOGLE_CLIENT_SECRET": "google-secret",
        "APPLE_TEAM_ID": "TEAM",
        "APPLE_KEY_ID": "KEY",
        "APPLE_PRIVATE_KEY": _pem(APPLE_KEY).replace("\n", "\\n"),
        "APPLE_BUNDLE_ID": BUNDLE,
        "APPLE_SERVICES_ID": SERVICES,
        "ENVIRONMENT": "development",
        "SMTP_HOST": None,
    }.items():
        monkeypatch.setattr(settings, name, value)
    monkeypatch.setattr(email_login, "RESEND_SECONDS", 0)
    return fake


@pytest.fixture
def anon(client):
    """A client that signs in with real tokens."""
    app.dependency_overrides.pop(get_current_user)
    return client


def go(client, name, redirect_uri=APP_URL) -> dict:
    """Ask for the provider's page. Returns what its address says."""
    res = client.get(
        f"{API}/{name}/authorize",
        params={"redirect_uri": redirect_uri, "challenge": sha(VERIFIER)},
    )
    assert res.status_code == 200, res.text
    return {k: v[0] for k, v in parse_qs(urlsplit(res.json()["url"]).query).items()}


def come_back(client, name, answer):
    call = {"follow_redirects": False}
    if name == "apple":
        return client.post(f"{API}/apple/callback", data=answer, **call)
    return client.get(f"{API}/google/callback", params=answer, **call)


def answer_of(res) -> dict:
    assert res.status_code == 303, res.text
    return {
        k: v[0] for k, v in parse_qs(urlsplit(res.headers["location"]).query).items()
    }


def browse(client, provider, name="google", /, **claims) -> dict:
    """All the way through the provider's page and back to the app."""
    asked = go(client, name)
    token = provider.token(name, asked["client_id"], asked["nonce"], **claims)
    code = provider.code(asked["client_id"], token, asked["redirect_uri"])
    return answer_of(come_back(client, name, {"state": asked["state"], "code": code}))


def finish(client, handoff, verifier=VERIFIER):
    return client.post(
        f"{API}/social/finish", json={"handoff": handoff, "verifier": verifier}
    )


def enter(client, provider, name="google", /, **claims) -> dict:
    res = finish(client, browse(client, provider, name, **claims)["handoff"])
    assert res.status_code == 200, res.text
    return res.json()


def create(client, answer, name="Ada Hiker") -> dict:
    assert answer["status"] == "new", answer
    res = client.post(
        f"{API}/email/signup",
        json={"signup_token": answer["signup_token"], "display_name": name},
    )
    assert res.status_code == 200, res.text
    return res.json()


def sheet(client, provider, name=None, code_claims=None, **claims):
    """Apple's own sheet on iOS."""
    asked = client.post(f"{API}/apple/sheet/start").json()
    token = provider.token("apple", BUNDLE, asked["nonce"], **claims)
    other = {**claims, **(code_claims or {})}
    traded = provider.token("apple", BUNDLE, asked["nonce"], **other)
    return client.post(
        f"{API}/apple/sheet/finish",
        json={
            "request": asked["request"],
            "identity_token": token,
            "authorization_code": provider.code(BUNDLE, traded),
            "name": name,
        },
    )


def identities(session, user_id) -> dict:
    rows = session.exec(
        select(AuthIdentity.provider, AuthIdentity.subject).where(
            AuthIdentity.user_id == user_id
        )
    ).all()
    return dict(rows)


# New and returning hikers


@pytest.mark.parametrize("name", ["google", "apple"])
def test_sign_up_then_sign_in(anon, provider, session, name):
    first = enter(anon, provider, name, name="Ada  Lovelace")
    assert first["name"] == "Ada Lovelace"
    assert session.exec(select(AuthIdentity)).all() == []  # Not before they finish
    made = create(anon, first)
    assert made["user"]["sign_in_methods"] == sorted(["email", name])
    assert made["user"]["email"] == "ada@example.com"

    again = enter(anon, provider, name)
    assert again["status"] == "signed_in"
    assert again["user"]["id"] == made["user"]["id"]
    me = anon.get("/api/v1/users/me", headers=auth(again))
    assert me.json()["sign_in_methods"] == sorted(["email", name])


def test_apple_sheet_signs_up_then_in(anon, provider):
    first = sheet(anon, provider, name="Ada Lovelace").json()
    assert first["name"] == "Ada Lovelace"
    made = create(anon, first)
    again = sheet(anon, provider).json()
    assert again["status"] == "signed_in"
    assert again["user"]["id"] == made["user"]["id"]


def test_apple_is_one_person_in_the_app_and_on_the_website(anon, provider):
    made = create(anon, sheet(anon, provider).json())
    assert enter(anon, provider, "apple")["user"]["id"] == made["user"]["id"]


def test_finishing_twice_makes_one_account(anon, provider):
    answer = enter(anon, provider)
    assert create(anon, answer)["user"]["id"] == create(anon, answer)["user"]["id"]


def test_a_changed_email_is_still_the_same_person(anon, provider):
    made = create(anon, enter(anon, provider))
    again = enter(anon, provider, email="new@example.com")
    assert again["user"]["id"] == made["user"]["id"]


@pytest.mark.parametrize(
    "user, name",
    [
        ('{"name": {"firstName": "Ada", "lastName": "Lovelace"}}', "Ada Lovelace"),
        ('{"name": {"firstName": "Ada", "lastName": null}}', "Ada"),
        ('{"name": "Ada"}', ""),
        ("[]", ""),
        ("{", ""),
        ("", ""),
    ],
)
def test_apples_website_sends_the_name_apart(anon, provider, user, name):
    asked = go(anon, "apple")
    token = provider.token("apple", SERVICES, asked["nonce"])
    code = provider.code(SERVICES, token, asked["redirect_uri"])
    answer = {"state": asked["state"], "code": code, "user": user}
    handoff = answer_of(come_back(anon, "apple", answer))["handoff"]
    assert finish(anon, handoff).json()["name"] == name


# One email is one account


@pytest.mark.parametrize("name", ["google", "apple", "sheet"])
def test_joins_the_account_with_the_same_email(anon, provider, session, name):
    made = sign_up(anon)
    claims = {"email": "Ada@Example.com"}
    if name == "sheet":
        joined = sheet(anon, provider, **claims).json()
    else:
        joined = enter(anon, provider, name, **claims)
    assert joined["status"] == "signed_in"
    assert joined["user"]["id"] == made["user"]["id"]
    method = "apple" if name == "sheet" else name
    assert joined["user"]["sign_in_methods"] == sorted(["email", method])


def test_email_opens_an_account_made_with_google(anon, provider):
    made = create(anon, enter(anon, provider))
    sent, _, code = start(anon)
    by_email = verify(anon, request=request_of(sent), code=code).json()
    assert by_email["status"] == "signed_in"
    assert by_email["user"]["id"] == made["user"]["id"]


def test_all_three_lead_to_one_account(anon, provider, session):
    made = create(anon, enter(anon, provider, "google"))
    assert enter(anon, provider, "apple")["user"]["id"] == made["user"]["id"]
    assert set(identities(session, made["user"]["id"])) == {"email", "google", "apple"}


def test_joins_an_account_made_while_signing_up(anon, provider):
    answer = enter(anon, provider)
    made = sign_up(anon)
    assert create(anon, answer)["user"]["id"] == made["user"]["id"]


@pytest.mark.parametrize("verified", [False, "false", None])
def test_an_unverified_email_never_joins_or_is_kept(anon, provider, session, verified):
    made = sign_up(anon)
    answer = enter(anon, provider, email_verified=verified)
    assert answer["status"] == "new"
    other = create(anon, answer)
    assert other["user"]["id"] != made["user"]["id"]
    assert other["user"]["email"] is None
    assert set(identities(session, other["user"]["id"])) == {"google"}


def test_apple_says_verified_as_text_too(anon, provider):
    made = sign_up(anon)
    joined = enter(anon, provider, "apple", email_verified="true")
    assert joined["user"]["id"] == made["user"]["id"]


@pytest.mark.parametrize("marked", [True, "true", None])
def test_a_hidden_email_is_not_shown_as_theirs(anon, provider, marked):
    relay = {"email": "x1@privaterelay.appleid.com", "is_private_email": marked}
    made = create(anon, sheet(anon, provider, **relay).json())
    assert made["user"]["email"] is None
    assert made["user"]["sign_in_methods"] == ["apple"]
    assert sheet(anon, provider, **relay).json()["status"] == "signed_in"


def test_no_email_at_all(anon, provider):
    made = create(anon, sheet(anon, provider, email=None).json())
    assert made["user"]["email"] is None


# An address that Google doesn't run may belong to someone else by now

ELSEWHERE = {"hd": None}


def prove(client, asked, connect=None):
    """Enter the emailed code, along with what Google's sign-in left."""
    sent, _, code = start(client, asked["email"])
    return verify(
        client, request=request_of(sent), code=code, connect=connect or asked["connect"]
    ).json()


def test_such_an_address_needs_a_code_to_join(anon, provider, session):
    made = sign_up(anon)
    asked = enter(anon, provider, **ELSEWHERE)
    assert asked["status"] == "check_email" and asked["email"] == "ada@example.com"
    assert set(identities(session, made["user"]["id"])) == {"email"}

    joined = prove(anon, asked)
    assert joined["status"] == "signed_in"
    assert joined["user"]["id"] == made["user"]["id"]
    assert joined["user"]["sign_in_methods"] == ["email", "google"]
    # Once is enough
    again = enter(anon, provider, **ELSEWHERE)
    assert again["status"] == "signed_in"
    assert again["user"]["id"] == made["user"]["id"]


def test_the_link_in_the_email_connects_too(anon, provider):
    made = sign_up(anon)
    asked = enter(anon, provider, **ELSEWHERE)
    sent, link, _ = start(anon, asked["email"])
    opened = {"token": token_of(link), "connect": asked["connect"]}
    # Not where it wasn't asked for, until they agree
    assert verify(anon, **opened).json()["status"] == "confirm"
    joined = verify(anon, **opened, request=request_of(sent)).json()
    assert joined["user"]["id"] == made["user"]["id"]
    assert joined["user"]["sign_in_methods"] == ["email", "google"]


def test_an_earlier_link_connects_once_they_agree(anon, provider):
    sign_up(anon)
    asked = enter(anon, provider, **ELSEWHERE)
    _, link, _ = start(anon, asked["email"])
    newer = request_of(start(anon, asked["email"])[0])
    opened = {"token": token_of(link), "connect": asked["connect"]}
    assert verify(anon, **opened, request=newer).json()["status"] == "confirm"
    joined = verify(anon, **opened, confirmed=True).json()
    assert joined["user"]["sign_in_methods"] == ["email", "google"]


def test_such_an_address_needs_a_code_to_sign_up(anon, provider, session):
    asked = enter(anon, provider, name="Ada Lovelace", **ELSEWHERE)
    answer = prove(anon, asked)
    assert answer["name"] == "Ada Lovelace"
    made = create(anon, answer)
    assert set(identities(session, made["user"]["id"])) == {"email", "google"}


def test_a_code_for_another_address_connects_nothing(anon, provider, session):
    made = sign_up(anon)
    asked = enter(anon, provider, **ELSEWHERE)
    other = prove(anon, {**asked, "email": "eve@example.com"})
    assert other["status"] == "new" and "name" not in other  # As by email alone
    assert set(identities(session, made["user"]["id"])) == {"email"}


@pytest.mark.parametrize("use", ["expired", "made up", "handoff"])
def test_a_bad_connect_token_only_signs_in_by_email(
    anon, provider, session, monkeypatch, use
):
    made = sign_up(anon)
    asked = enter(anon, provider, **ELSEWHERE)
    connect = {"made up": "x", "handoff": browse(anon, provider)["handoff"]}.get(use)
    if use == "expired":
        monkeypatch.setattr(social_login, "CONNECT_MINUTES", -1)
    assert prove(anon, asked, connect)["user"]["id"] == made["user"]["id"]
    assert set(identities(session, made["user"]["id"])) == {"email"}


def test_a_code_asked_for_much_later_still_connects(anon, provider):
    sign_up(anon)
    asked = enter(anon, provider, **ELSEWHERE)
    fernet = secret_text._fernet()
    older = fernet.encrypt_at_time(
        fernet.decrypt(asked["connect"]), int(time.time()) - 70 * 60
    )
    joined = prove(anon, asked, older.decode())
    assert joined["user"]["sign_in_methods"] == ["email", "google"]


def test_the_connect_token_makes_no_account_by_itself(anon, provider):
    asked = enter(anon, provider, **ELSEWHERE)
    body = {"signup_token": asked["connect"], "display_name": "Eve"}
    assert anon.post(f"{API}/email/signup", json=body).status_code == 400


@pytest.mark.parametrize(
    "claims", [{"email": "Ada@Gmail.com", "hd": None}, {"hd": "example.com"}]
)
def test_google_answers_for_its_own_mail(anon, provider, claims):
    made = sign_up(anon, claims.get("email", "ada@example.com").lower())
    assert enter(anon, provider, **claims)["user"]["id"] == made["user"]["id"]


def test_an_address_that_only_looks_like_gmail(anon, provider):
    claims = {"email": "ada@notgmail.com", "hd": None}
    assert enter(anon, provider, **claims)["status"] == "check_email"


# What must be refused


def test_only_the_device_that_asked_can_finish(anon, provider):
    handoff = browse(anon, provider)["handoff"]
    assert finish(anon, handoff, "someone else's").status_code == 400
    assert finish(anon, handoff).status_code == 200


def test_a_handoff_expires(anon, provider, monkeypatch):
    handoff = browse(anon, provider)["handoff"]
    now = time.time()
    monkeypatch.setattr(time, "time", lambda: now + 6 * 60)
    assert finish(anon, handoff).status_code == 400


def test_tokens_work_only_for_their_own_step(anon, provider):
    handoff = browse(anon, provider)["handoff"]
    signup = finish(anon, handoff).json()["signup_token"]
    assert finish(anon, signup).status_code == 400
    res = anon.post(
        f"{API}/email/signup", json={"signup_token": handoff, "display_name": "Ada"}
    )
    assert res.status_code == 400
    me = anon.get("/api/v1/users/me", headers={"Authorization": f"Bearer {signup}"})
    assert me.status_code in (401, 403)


def test_the_address_gives_nothing_away(anon, provider):
    handoff = browse(anon, provider)["handoff"]
    plain = base64.urlsafe_b64decode(handoff)
    assert b"ada@example.com" not in plain and b"google-ada" not in plain


@pytest.mark.parametrize(
    "claims",
    [
        {"aud": "another-app"},
        {"iss": "https://accounts.example.com"},
        {"exp": int(time.time()) - 60},
        {"nonce": "of another sign-in"},
        {"nonce": None},
        {"key": OTHER_KEY},
        {"kid": "unknown"},
        {"sub": None},
        {"exp": None},
    ],
)
@pytest.mark.parametrize("name", ["google", "apple"])
def test_bad_identity_tokens(anon, provider, claims, name):
    assert browse(anon, provider, name, **claims) == {"social_error": "failed"}
    if name == "apple":
        assert sheet(anon, provider, **claims).status_code == 400


def test_an_unsigned_or_self_signed_token_is_refused(anon, provider):
    asked = go(anon, "google")
    claims = jwt.get_unverified_claims(
        provider.token("google", GOOGLE_ID, asked["nonce"])
    )
    forged = jwt.encode(claims, GOOGLE_ID, "HS256", headers={"kid": "one"})
    code = provider.code(GOOGLE_ID, forged, asked["redirect_uri"])
    res = come_back(anon, "google", {"state": asked["state"], "code": code})
    assert answer_of(res) == {"social_error": "failed"}


def test_a_code_works_once(anon, provider):
    asked = go(anon, "google")
    token = provider.token("google", GOOGLE_ID, asked["nonce"])
    answer = {
        "state": asked["state"],
        "code": provider.code(GOOGLE_ID, token, asked["redirect_uri"]),
    }
    assert "handoff" in answer_of(come_back(anon, "google", answer))
    assert answer_of(come_back(anon, "google", answer)) == {"social_error": "failed"}


def test_the_sheets_code_must_be_the_same_persons(anon, provider):
    res = sheet(anon, provider, code_claims={"sub": "apple-eve"})
    assert res.status_code == 400


def test_state_is_checked(anon):
    asked = go(anon, "google")
    assert come_back(anon, "google", {"state": "made up"}).status_code == 400
    # Nor one from the other provider
    res = come_back(anon, "apple", {"state": asked["state"], "code": "x"})
    assert res.status_code == 400


@pytest.mark.parametrize(
    "name, error, said",
    [
        ("google", "access_denied", "cancelled"),
        ("apple", "user_cancelled_authorize", "cancelled"),
        ("google", "server_error", "failed"),
        ("google", "", "failed"),
    ],
)
def test_backing_out(anon, name, error, said):
    asked = go(anon, name)
    res = come_back(anon, name, {"state": asked["state"], "error": error})
    assert answer_of(res) == {"social_error": said}


def test_provider_down(anon, provider):
    asked = go(anon, "google")
    provider.is_down = True
    res = come_back(anon, "google", {"state": asked["state"], "code": "x"})
    assert answer_of(res) == {"social_error": "failed"}


def test_asking_for_the_page(anon):
    google, apple = go(anon, "google"), go(anon, "apple")
    assert google["redirect_uri"].endswith("/api/v1/auth/google/callback")
    assert google["scope"] == "openid email profile"
    assert apple["client_id"] == SERVICES
    assert apple["response_mode"] == "form_post"
    bad = {"redirect_uri": "https://evil.example", "challenge": sha("x")}
    assert anon.get(f"{API}/google/authorize", params=bad).status_code == 400
    bad = {"redirect_uri": APP_URL, "challenge": "short"}
    assert anon.get(f"{API}/google/authorize", params=bad).status_code == 400
    ok = {"redirect_uri": APP_URL, "challenge": sha("x")}
    assert anon.get(f"{API}/myspace/authorize", params=ok).status_code == 422


def test_an_address_with_a_query_keeps_it(anon):
    asked = go(anon, "google", "http://localhost:8081/auth/email?a=b")
    res = come_back(anon, "google", {"state": asked["state"], "error": "access_denied"})
    assert res.headers["location"] == (
        "http://localhost:8081/auth/email?a=b&social_error=cancelled"
    )


@pytest.mark.parametrize(
    "missing, gone",
    [
        ("GOOGLE_CLIENT_SECRET", {"google"}),
        ("APPLE_SERVICES_ID", {"apple"}),
        ("APPLE_PRIVATE_KEY", {"apple", "apple_native"}),
    ],
)
def test_only_what_is_set_up_is_offered(anon, monkeypatch, missing, gone):
    monkeypatch.setattr(settings, missing, "")
    offered = anon.get(f"{API}/providers").json()
    assert {name for name, is_on in offered.items() if not is_on} == gone
    for name in gone - {"apple_native"}:
        params = {"redirect_uri": APP_URL, "challenge": sha("x")}
        res = anon.get(f"{API}/{name}/authorize", params=params)
        assert res.status_code == 503
    sheet_status = anon.post(f"{API}/apple/sheet/start").status_code
    assert sheet_status == (503 if "apple_native" in gone else 200)


def test_signing_keys_are_kept_and_looked_up_sparingly(anon, provider):
    enter(anon, provider)
    for _ in range(3):
        browse(anon, provider, kid="unknown")
    assert provider.key_fetches == 1


# Leaving


def apple_tokens(session) -> dict:
    """Which of our ids each was given to, and its token."""
    rows = session.exec(select(AppleToken.client_id, AppleToken.refresh_token)).all()
    return dict(rows)


def leave(client, made):
    call = {"json": {"confirm": "DELETE"}, "headers": auth(made)}
    assert client.request("DELETE", "/api/v1/users/me", **call).status_code == 204


@pytest.fixture
def no_wait(monkeypatch):
    monkeypatch.setattr(social_login.time, "sleep", lambda _: None)


def test_apple_tokens_are_encrypted_and_renewed(anon, provider, session):
    create(anon, sheet(anon, provider).json())
    stored = session.execute(text("select refresh_token from apple_tokens"))
    assert stored.scalar_one().startswith(secret_text.ENCRYPTED)
    first = apple_tokens(session)
    sheet(anon, provider)
    stored = session.execute(text("select refresh_token from apple_tokens"))
    assert stored.scalar_one().startswith(secret_text.ENCRYPTED)
    assert apple_tokens(session).keys() == first.keys() == {BUNDLE}
    assert apple_tokens(session) != first


def test_deleting_the_account_ends_apples_access(anon, provider, session):
    made = create(anon, sheet(anon, provider).json())
    enter(anon, provider, "apple")
    tokens = apple_tokens(session)
    assert tokens.keys() == {BUNDLE, SERVICES}  # The app's and the website's
    leave(anon, made)
    assert dict(provider.revoked) == tokens and len(provider.revoked) == 2
    assert apple_tokens(session) == {}
    session.expire_all()
    assert session.get(User, made["user"]["id"]) is None
    assert session.exec(select(AuthIdentity)).all() == []
    # Coming back starts afresh
    assert sheet(anon, provider).json()["status"] == "new"


def test_two_apple_accounts_on_one_account_are_both_ended(anon, provider, session):
    made = create(anon, sheet(anon, provider).json())
    # Someone can move their address to another Apple Account
    other = sheet(anon, provider, sub="apple-ada-2").json()
    assert other["user"]["id"] == made["user"]["id"]
    tokens = set(session.exec(select(AppleToken.refresh_token)).all())
    assert len(tokens) == 2
    leave(anon, made)
    assert {token for _, token in provider.revoked} == tokens


@pytest.mark.parametrize("again", ["sheet", "website", "deletion"])
def test_apple_is_told_later_if_it_didnt_answer(
    anon, provider, session, no_wait, again
):
    made = create(anon, sheet(anon, provider).json())
    tokens = apple_tokens(session)
    provider.revoke_status = 500
    leave(anon, made)
    assert len(provider.revoked) == 3
    kept = session.exec(
        select(AppleToken.user_id, AppleToken.subject, AppleToken.refresh_token)
    ).all()
    assert kept == [(None, None, tokens[BUNDLE])]

    provider.revoke_status, provider.revoked = 200, []
    if again == "sheet":
        sheet(anon, provider, sub="apple-ben", email="ben@example.com")
    elif again == "website":
        enter(anon, provider, "apple", sub="apple-ben", email="ben@example.com")
    else:
        leave(anon, sign_up(anon))
    assert dict(provider.revoked) == tokens
    assert apple_tokens(session) == {}


def test_an_admin_deleting_the_account_ends_it_too(anon, provider, session):
    made = create(anon, sheet(anon, provider).json())
    tokens = apple_tokens(session)
    reporter = User(display_name="Ben", username="ben")
    session.add(reporter)
    session.flush()
    ada = uuid.UUID(made["user"]["id"])
    report = Report(reporter_id=reporter.id, reported_id=ada, reason="spam")
    session.add(report)
    session.commit()
    app.dependency_overrides[get_current_admin_user] = lambda: reporter
    res = anon.post(f"/api/v1/admin/reports/{report.id}/delete-account")
    assert res.status_code == 204, res.text
    assert dict(provider.revoked) == tokens
    assert apple_tokens(session) == {}


def test_nobody_elses_token_is_ended(anon, provider, session):
    create(anon, sheet(anon, provider).json())
    leave(anon, sign_up(anon, "ben@example.com"))
    assert provider.revoked == [] and len(apple_tokens(session)) == 1


def test_google_keeps_no_token(anon, provider, session: Session):
    create(anon, enter(anon, provider))
    assert apple_tokens(session) == {}
