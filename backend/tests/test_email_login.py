import re
import smtplib
import time
from datetime import datetime, timedelta
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, select

from app.api.deps import get_current_user
from app.core.config import settings
from app.main import app
from app.models.models import EmailLogin, StravaAccount, User

APP_URL = "http://localhost:8081/auth/email"
EMAIL = "ada@example.com"
EXCHANGE = "app.api.v1.endpoints.strava.strava_service.exchange_code_for_token"


@pytest.fixture
def anon(client: TestClient) -> TestClient:
    """A client that signs in with real tokens."""
    app.dependency_overrides.pop(get_current_user)
    return client


def start(client, email=EMAIL, redirect_uri=APP_URL):
    """Ask for a sign-in email. Returns the response, link and code."""
    with patch("app.services.email_login._send") as send:
        res = client.post(
            "/api/v1/auth/email/start",
            json={"email": email, "redirect_uri": redirect_uri},
        )
    return (res, *send.call_args.args[1:]) if send.called else (res, None, None)


def token_of(link):
    return parse_qs(urlsplit(link).query)["token"][0]


def verify(client, **body):
    return client.post("/api/v1/auth/email/verify", json=body)


def sign_up(client, email=EMAIL, name="Ada Hiker") -> dict:
    _, _, code = start(client, email)
    signup_token = verify(client, email=email, code=code).json()["signup_token"]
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

    _, link, _ = start(anon, " Ada@Example.com ")
    again = verify(anon, token=token_of(link)).json()
    assert again["status"] == "signed_in"
    assert again["user"]["id"] == first["user"]["id"]


def test_taken_username_gets_a_number(anon):
    sign_up(anon)
    assert sign_up(anon, "b@example.com")["user"]["username"] == "adahiker1"


def test_link_and_code_work_once_between_them(anon):
    _, link, code = start(anon)
    assert verify(anon, token=token_of(link)).status_code == 200
    assert verify(anon, token=token_of(link)).status_code == 400
    assert verify(anon, email=EMAIL, code=code).status_code == 400


def test_expired_login(anon, session: Session):
    _, link, code = start(anon)
    login = session.exec(select(EmailLogin)).one()
    login.expires_at = datetime.utcnow() - timedelta(seconds=1)
    session.add(login)
    session.commit()
    assert verify(anon, token=token_of(link)).status_code == 400
    assert verify(anon, email=EMAIL, code=code).status_code == 400


def test_code_locks_after_five_wrong_guesses(anon):
    _, _, code = start(anon)
    wrong = "000000" if code != "000000" else "000001"
    for _ in range(5):
        assert verify(anon, email=EMAIL, code=wrong).status_code == 400
    assert verify(anon, email=EMAIL, code=code).status_code == 400


def test_code_is_tied_to_its_address(anon):
    _, _, code = start(anon)
    start(anon, "other@example.com")
    with patch("app.services.email_login.secrets.randbelow", return_value=1):
        start(anon, "third@example.com")
    if code != "000001":
        assert verify(anon, email="third@example.com", code=code).status_code == 400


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
    assert opened.headers["location"] == f"cairn-app://auth/email?token={token_of(link)}"

    bad = anon.get(
        "/api/v1/auth/email/open",
        params={"token": "x", "redirect_uri": "https://evil.example"},
        follow_redirects=False,
    )
    assert bad.status_code == 400


def test_signup_token_is_not_a_login(anon):
    _, _, code = start(anon)
    token = verify(anon, email=EMAIL, code=code).json()["signup_token"]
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
    assert re.search(r"\b\d{6}\b", message.get_content())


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
