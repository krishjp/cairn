import re
import smtplib
import time
from datetime import timedelta
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, select

from app.api.v1.endpoints.auth import _normalize_email
from app.api.deps import get_current_user
from app.core.config import Settings, settings
from app.main import app
from app.models.models import EmailLogin, StravaAccount, User
from app.services import email_login

APP_URL = "http://localhost:8081/auth/email"
EMAIL = "ada@example.com"
EXCHANGE = "app.api.v1.endpoints.strava.strava_service.exchange_code_for_token"


@pytest.fixture
def anon(client: TestClient) -> TestClient:
    """A client that signs in with real tokens."""
    app.dependency_overrides.pop(get_current_user)
    return client


@pytest.fixture(autouse=True)
def development(monkeypatch):
    monkeypatch.setattr(settings, "ENVIRONMENT", "development")
    monkeypatch.setattr(settings, "SMTP_HOST", None)
    monkeypatch.setattr(settings, "CLIENT_IP_HEADER", None)
    # Its own tests turn the wait back on
    monkeypatch.setattr(email_login, "RESEND_SECONDS", 0)


def start(client, email=EMAIL, redirect_uri=APP_URL, headers=None):
    """Ask for a sign-in email. Returns the response, link and code."""
    with patch("app.services.email_login._send") as send:
        res = client.post(
            "/api/v1/auth/email/start",
            json={"email": email, "redirect_uri": redirect_uri},
            headers=headers,
        )
    return (res, *send.call_args.args[1:]) if send.called else (res, None, None)


def ask(client, email, network=None):
    """Ask for a sign-in email from a network, when the header for it is set."""
    headers = {"x-real-ip": network} if network else None
    return start(client, email, headers=headers)[0]


def token_of(link):
    return parse_qs(urlsplit(link).query)["token"][0]


def request_of(res):
    return res.json()["request"]


def wrong(code):
    return "000000" if code != "000000" else "000001"


def age(session, **delta):
    """Make every sign-in email older."""
    for login in session.exec(select(EmailLogin)).all():
        login.created_at -= timedelta(**delta)
        login.expires_at -= timedelta(**delta)
        session.add(login)
    session.commit()


def verify(client, **body):
    return client.post("/api/v1/auth/email/verify", json=body)


def sign_up(client, email=EMAIL, name="Ada Hiker") -> dict:
    sent, _, code = start(client, email)
    signup_token = verify(client, request=request_of(sent), code=code).json()[
        "signup_token"
    ]
    res = client.post(
        "/api/v1/auth/email/signup",
        json={"signup_token": signup_token, "display_name": name},
    )
    assert res.status_code == 200
    return res.json()


def auth(login: dict) -> dict:
    return {"Authorization": f"Bearer {login['token']}"}


def test_sign_up_then_sign_in(anon):
    first = sign_up(anon)
    assert first["user"]["username"] == "adahiker"
    assert first["user"]["email"] == EMAIL
    assert first["user"]["strava_linked"] is False
    me = anon.get("/api/v1/users/me", headers=auth(first))
    assert me.json()["id"] == first["user"]["id"]

    sent, link, _ = start(anon, " Ada@Example.com ")
    again = verify(anon, token=token_of(link), request=request_of(sent)).json()
    assert again["status"] == "signed_in"
    assert again["user"]["id"] == first["user"]["id"]


def test_taken_username_gets_a_number(anon):
    sign_up(anon)
    assert sign_up(anon, "b@example.com")["user"]["username"] == "adahiker1"


def test_link_and_code_work_once_between_them(anon):
    sent, link, code = start(anon)
    request = request_of(sent)
    assert verify(anon, token=token_of(link), request=request).status_code == 200
    assert verify(anon, token=token_of(link), request=request).status_code == 400
    assert verify(anon, request=request, code=code).status_code == 400


def test_code_expires_before_link(anon, session: Session):
    sent, link, code = start(anon)
    request = request_of(sent)
    age(session, minutes=5, seconds=1)
    assert verify(anon, request=request, code=code).status_code == 400
    assert verify(anon, token=token_of(link), request=request).status_code == 200


def test_link_expires(anon, session: Session):
    sent, link, _ = start(anon)
    age(session, minutes=15, seconds=1)
    res = verify(anon, token=token_of(link), request=request_of(sent))
    assert res.status_code == 400


def test_code_works_only_with_the_request_that_sent_it(anon):
    _, _, code = start(anon)
    someone_else, _, their_code = start(anon)
    if code != their_code:
        res = verify(anon, request=request_of(someone_else), code=code)
        assert res.status_code == 400
    for request in (None, "", "junk", sign_up(anon, "b@example.com")["token"]):
        assert verify(anon, request=request, code=code).status_code == 400


def test_link_opened_elsewhere_asks_first(anon):
    _, link, _ = start(anon)
    other, _, _ = start(anon, "other@example.com")
    for request in (None, request_of(other)):
        res = verify(anon, token=token_of(link), request=request)
        assert res.json() == {"status": "confirm", "email": EMAIL}
    # Asking didn't use the link up
    res = verify(anon, token=token_of(link), confirmed=True)
    assert res.json()["status"] == "new"


def test_code_locks_after_five_wrong_guesses(anon):
    sent, _, code = start(anon)
    request = request_of(sent)
    for _ in range(5):
        assert verify(anon, request=request, code=wrong(code)).status_code == 400
    assert verify(anon, request=request, code=code).status_code == 400


def test_new_emails_do_not_give_endless_guesses(anon, session: Session):
    for _ in range(2):
        sent, _, code = start(anon)
        for _ in range(5):
            verify(anon, request=request_of(sent), code=wrong(code))
    sent, link, code = start(anon)
    request = request_of(sent)
    assert verify(anon, request=request, code=code).status_code == 429
    # The owner still gets in
    assert verify(anon, token=token_of(link), request=request).status_code == 200

    age(session, days=1, seconds=1)
    sent, _, code = start(anon)
    assert verify(anon, request=request_of(sent), code=code).status_code == 200


def test_guessing_across_addresses_is_limited(anon):
    for i in range(20):
        sent, _, code = start(anon, f"victim{i}@example.com")
        if i < 19:
            verify(anon, request=request_of(sent), code=wrong(code))
    request = request_of(sent)
    assert verify(anon, request=request, code=wrong(code)).status_code == 400
    assert verify(anon, request=request, code=code).status_code == 429


def test_emails_per_network_address_are_limited(anon, session: Session, monkeypatch):
    monkeypatch.setattr(settings, "CLIENT_IP_HEADER", "CF-Connecting-IP")

    def ask(i, ip):
        headers = {"CF-Connecting-IP": ip}
        return start(anon, f"a{i}@example.com", headers=headers)[0].status_code

    assert [ask(i, "203.0.113.7") for i in range(21)] == [200] * 20 + [429]
    assert ask(30, "203.0.113.8") == 200
    # One IPv6 customer has far more than one address
    assert [ask(40 + i, f"2001:db8::{i}") for i in range(21)] == [200] * 20 + [429]
    assert "203.0.113" not in str(
        [login.model_dump() for login in session.exec(select(EmailLogin)).all()]
    )


def test_faked_address_header_is_ignored(anon):
    codes = [
        start(anon, f"a{i}@example.com", headers={"CF-Connecting-IP": f"10.0.0.{i}"})
        for i in range(21)
    ]
    assert codes[-1][0].status_code == 429


def test_old_sign_in_emails_are_deleted(anon, session: Session):
    start(anon)
    age(session, hours=49)
    start(anon, "other@example.com")
    assert [x.email for x in session.exec(select(EmailLogin))] == ["other@example.com"]


def test_production_never_logs_codes(anon, monkeypatch):
    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    res, link, _ = start(anon)
    assert res.status_code == 503
    assert link is None


@pytest.mark.parametrize(
    "unsafe",
    [
        {"SECRET_KEY": ""},
        {"SECRET_KEY": "your_secret_key_for_development_change_in_prod"},
        {"STRAVA_MOCK": True},
        {"ALLOWED_REDIRECT_ORIGINS": "https://cairn.example, exp://"},
    ],
)
def test_unsafe_production_settings(unsafe):
    safe = {
        "SECRET_KEY": "x" * 32,
        "STRAVA_MOCK": False,
        "ALLOWED_REDIRECT_ORIGINS": "cairn-app://,https://cairn.example",
    }
    assert Settings(**safe).unsafe_settings() == []
    assert len(Settings(**{**safe, **unsafe}).unsafe_settings()) == 1


def test_secrets_are_not_stored(anon, session: Session):
    _, link, code = start(anon)
    stored = str(session.exec(select(EmailLogin)).one().model_dump())
    assert token_of(link) not in stored
    assert f"'{code}'" not in stored


def test_emails_per_address_are_limited(anon):
    assert [start(anon)[0].status_code for _ in range(6)] == [200] * 5 + [429]
    assert start(anon, "other@example.com")[0].status_code == 200


@pytest.mark.parametrize(
    "email", ["", "ada", "a@b", "a@b.c\nBcc: x@y.z", "a b@c.d", "a@b.c,d@e.f"]
)
def test_bad_addresses(anon, email):
    assert start(anon, email)[0].status_code == 400


def test_link_targets(anon):
    assert start(anon, redirect_uri="https://evil.example")[0].status_code == 400
    assert start(anon)[1].startswith(f"{APP_URL}?token=")

    # Apps are reached through this server, whatever Host the request claimed.
    with patch("app.services.email_login._send") as send:
        anon.post(
            "/api/v1/auth/email/start",
            json={"email": EMAIL, "redirect_uri": "cairn-app://auth/email"},
            headers={"Host": "evil.example"},
        )
    link = send.call_args.args[1]
    assert link.startswith(settings.PUBLIC_API_URL)
    url = urlsplit(link)
    opened = anon.get(f"{url.path}?{url.query}", follow_redirects=False)
    assert (
        opened.headers["location"] == f"cairn-app://auth/email?token={token_of(link)}"
    )

    bad = anon.get(
        "/api/v1/auth/email/open",
        params={"token": "x", "redirect_uri": "https://evil.example"},
        follow_redirects=False,
    )
    assert bad.status_code == 400


def test_signup_token_is_not_a_login(anon):
    sent, _, code = start(anon)
    token = verify(anon, request=request_of(sent), code=code).json()["signup_token"]
    me = anon.get("/api/v1/users/me", headers={"Authorization": f"Bearer {token}"})
    assert me.status_code == 403


def test_login_token_cannot_sign_up(anon):
    res = anon.post(
        "/api/v1/auth/email/signup",
        json={"signup_token": sign_up(anon)["token"], "display_name": "X"},
    )
    assert res.status_code == 400


def test_email_is_sent_over_verified_tls(anon, monkeypatch):
    monkeypatch.setattr(settings, "SMTP_HOST", "smtp.example.com")
    with patch("app.services.email_login.smtplib.SMTP") as smtp_class:
        res = anon.post(
            "/api/v1/auth/email/start", json={"email": EMAIL, "redirect_uri": APP_URL}
        )
    assert res.status_code == 200
    smtp = smtp_class.return_value.__enter__.return_value
    assert smtp.starttls.call_args.kwargs["context"].check_hostname
    message = smtp.send_message.call_args.args[0]
    assert message["To"] == EMAIL
    text = message.get_body(("plain",)).get_content()
    html = message.get_body(("html",)).get_content()
    code = re.search(r"\b\d{6}\b", text)[0]
    link = re.search(r"https?://\S+", text)[0]
    # The same link, as a button rather than written out
    assert code in html and f'href="{link.replace("&", "&amp;")}"' in html
    assert ">Sign in to Ometto</a>" in html
    assert html.count("http") == 1


def test_failed_email_is_reported(anon, monkeypatch):
    monkeypatch.setattr(settings, "SMTP_HOST", "smtp.example.com")
    with patch(
        "app.services.email_login.smtplib.SMTP", side_effect=smtplib.SMTPException
    ):
        res = anon.post(
            "/api/v1/auth/email/start", json={"email": EMAIL, "redirect_uri": APP_URL}
        )
    assert res.status_code == 502


def test_email_is_not_shown_to_others(anon):
    sign_up(anon)
    other = sign_up(anon, "b@example.com", "Bo")
    found = anon.get(
        "/api/v1/users/search", params={"query": "ada"}, headers=auth(other)
    )
    assert len(found.json()) == 1
    assert EMAIL not in found.text


# --- Linking Strava ---


def link_state(client, login) -> str:
    res = client.post(
        "/api/v1/strava/link/start",
        params={"redirect_uri": "http://localhost:8081"},
        headers=auth(login),
    )
    return parse_qs(urlsplit(res.json()["url"]).query)["state"][0]


def finish_link(client, login, state, strava_id=4242):
    data = {
        "athlete": {"id": strava_id},
        "access_token": "a",
        "refresh_token": "r",
        "expires_at": int(time.time()) + 3600,
    }
    with patch(EXCHANGE, return_value=data):
        return client.post(
            "/api/v1/strava/link/finish",
            json={"code": "abc", "state": state},
            headers=auth(login),
        )


def test_link_strava(anon, session: Session):
    ada = sign_up(anon)
    state = link_state(anon, ada)

    with patch(EXCHANGE) as exchange:
        back = anon.get(
            "/api/v1/strava/callback",
            params={"code": "abc", "state": state},
            follow_redirects=False,
        )
    exchange.assert_not_called()
    query = parse_qs(urlsplit(back.headers["location"]).query)
    assert back.headers["location"].startswith("http://localhost:8081?")
    assert query == {"status": ["link"], "code": ["abc"], "state": [state]}

    res = finish_link(anon, ada, state)
    assert res.status_code == 200
    assert res.json()["strava_linked"] is True
    assert str(session.get(StravaAccount, 4242).user_id) == ada["user"]["id"]
    assert len(session.exec(select(User)).all()) == 1
    # Reconnecting the same account is fine; swapping it for another is not.
    assert finish_link(anon, ada, link_state(anon, ada)).status_code == 200
    assert finish_link(anon, ada, link_state(anon, ada), 5).status_code == 409


def test_strava_cannot_be_linked_to_someone_else(anon):
    ada = sign_up(anon)
    bo = sign_up(anon, "b@example.com", "Bo")
    # Bo approves a request that Ada started
    assert finish_link(anon, bo, link_state(anon, ada)).status_code == 400
    # Ada's Strava account can't also be Bo's
    assert finish_link(anon, ada, link_state(anon, ada)).status_code == 200
    assert finish_link(anon, bo, link_state(anon, bo)).status_code == 409


def test_a_new_email_waits_a_little(anon, monkeypatch):
    monkeypatch.setattr(email_login, "RESEND_SECONDS", 15)
    assert ask(anon, "me@example.com").status_code == 200

    again = ask(anon, "me@example.com")

    assert again.status_code == 429
    assert 0 < int(again.headers["Retry-After"]) <= 15
    assert ask(anon, "you@example.com").status_code == 200  # Each address has its own


def test_a_stranger_cannot_use_up_someones_sign_ins(anon, monkeypatch):
    monkeypatch.setattr(settings, "CLIENT_IP_HEADER", "x-real-ip")
    stranger = [ask(anon, "me@example.com", "10.0.0.1") for _ in range(8)]
    assert [r.status_code for r in stranger] == [200] * 5 + [429] * 3

    assert ask(anon, "me@example.com", "10.0.0.2").status_code == 200


def test_an_inbox_cannot_be_flooded(anon, monkeypatch):
    monkeypatch.setattr(settings, "CLIENT_IP_HEADER", "x-real-ip")
    sent = [
        ask(anon, "me@example.com", f"10.0.{network}.1").status_code
        for network in range(7)
        for _ in range(5)
    ]
    # Ten to the address, then one for each network that hasn't had one
    assert sent.count(200) == 10 + 5

    late = [ask(anon, "me@example.com", f"10.1.{n}.1") for n in range(20)]

    assert [r.status_code for r in late].count(200) == 30 - 15


REVIEW = "reviewer@example.com"
REVIEW_CODE = "482913"


@pytest.fixture
def review(monkeypatch):
    monkeypatch.setattr(settings, "REVIEW_EMAIL", REVIEW)
    monkeypatch.setattr(settings, "REVIEW_CODE", REVIEW_CODE)


def test_reviewer_signs_in_with_the_fixed_code_and_no_email(anon, review, monkeypatch):
    # Nothing is sent, so it works even where no email could be
    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    sent, _, code = start(anon, REVIEW)
    assert sent.status_code == 200 and code is None
    new = verify(anon, request=sent.json()["request"], code=REVIEW_CODE).json()
    assert new["status"] == "new"


def test_the_fixed_code_is_only_for_the_review_address(anon, review):
    sent, _, code = start(anon)
    assert code is not None
    if code != REVIEW_CODE:
        res = verify(anon, request=sent.json()["request"], code=REVIEW_CODE)
        assert res.status_code == 400


def test_the_fixed_code_never_opens_an_admin(anon, review, session: Session):
    sent = start(anon, REVIEW)[0]
    new = verify(anon, request=sent.json()["request"], code=REVIEW_CODE).json()
    anon.post(
        "/api/v1/auth/email/signup",
        json={"signup_token": new["signup_token"], "display_name": "Ada Hiker"},
    )
    user = session.exec(select(User).where(User.display_name == "Ada Hiker")).one()
    user.is_admin = True
    session.add(user)
    session.commit()
    assert start(anon, REVIEW)[2] is not None  # Sent by email like anyone's


def test_guessing_the_fixed_code_is_limited(anon, review, monkeypatch):
    for limit in ("MAX_EMAILS_PER_REQUESTER_HOUR", "MAX_EMAILS_PER_HOUR"):
        monkeypatch.setattr(email_login, limit, 100)

    def guess() -> int:
        request = start(anon, REVIEW)[0].json()["request"]
        return verify(anon, request=request, code="000001").status_code

    for _ in range(email_login.MAX_WRONG_CODES_PER_DAY):
        assert guess() == 400
    assert guess() == 429


@pytest.mark.parametrize(
    "email, code",
    [
        (REVIEW, None),
        (None, REVIEW_CODE),
        (REVIEW, "12345"),
        (REVIEW, "000000"),
        (REVIEW, "123456"),
        (REVIEW, "654321"),
        (REVIEW, "abcdef"),
    ],
)
def test_a_weak_or_half_set_review_sign_in_is_unsafe(email, code):
    settings = Settings(
        SECRET_KEY="x" * 32,
        STRAVA_MOCK=False,
        ALLOWED_REDIRECT_ORIGINS="cairn-app://",
        REVIEW_EMAIL=email,
        REVIEW_CODE=code,
    )
    assert len(settings.unsafe_settings()) == 1


def test_what_is_an_address():
    good = (
        (" A.b+c@Sub.Example.co.uk ", "a.b+c@sub.example.co.uk"),
        ("é@b.co", "é@b.co"),
    )
    for typed, address in good:
        assert _normalize_email(typed) == address
    bad = (
        "a@b,a@b..c,a@b.c.,a@.b,@b.c,a b@c.de,a@b@c.de,a<b@c.de,a\nb@c.de,ab.de".split(
            ","
        )
    )
    for typed in [*bad, "a,b@c.de", f"{'a' * 250}@b.co", ""]:
        with pytest.raises(ValueError):
            _normalize_email(typed)
