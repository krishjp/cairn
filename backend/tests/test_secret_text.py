"""Strava's tokens are encrypted where they are stored."""

from sqlalchemy import text

from app.models.models import StravaAccount, User


def test_tokens_are_stored_encrypted_and_read_back(session):
    user = User(display_name="Ana", username="ana")
    session.add(user)
    session.flush()
    account = StravaAccount(strava_id=1, user_id=user.id, access_token="secret")
    session.add(account)
    session.flush()
    stored = text("select access_token from strava_accounts where strava_id = 1")

    assert "secret" not in session.execute(stored).scalar_one()
    session.expire(account)
    assert account.access_token == "secret"
    assert account.refresh_token is None

    session.execute(text("update strava_accounts set access_token = 'from before'"))
    session.expire(account)
    assert account.access_token == "from before"
