# ruff: noqa: E402
import os

# Before the app is imported: it refuses to start with development settings otherwise
os.environ.setdefault("ENVIRONMENT", "development")

import pytest
from sqlalchemy import event, inspect
from sqlmodel import Session, select
import uuid
from app.main import app
from app.core.db import engine, get_session
from fastapi.testclient import TestClient


@pytest.fixture(name="session")
def session_fixture():
    # For unit tests, we'll use a transaction that rolls back to keep the DB clean
    connection = engine.connect()
    transaction = connection.begin()
    session = Session(bind=connection)
    # Users in the order added. A query returns rows in no particular order.
    session.info["added_users"] = added = []
    event.listen(
        session,
        "after_attach",
        lambda _, obj: added.append(obj) if isinstance(obj, User) else None,
    )

    yield session

    session.close()
    transaction.rollback()
    connection.close()


@pytest.fixture(autouse=True)
def no_map_files(monkeypatch, tmp_path):
    """Or imports in tests would read the maps that you downloaded."""
    monkeypatch.setattr(osm_files, "MAPS", tmp_path / "maps")


@pytest.fixture(autouse=True)
def no_elevation_files(monkeypatch, tmp_path):
    """Or tests would download elevation files, and read yours."""
    monkeypatch.setattr(elevation_files, "FOLDER", tmp_path / "dem")
    monkeypatch.setattr(elevation_files, "download", lambda name: None)


@pytest.fixture(autouse=True)
def nothing_kept():
    """Or a test would find the trails of the one before it."""
    trail_tiles.kept_tiles.forget()
    places.kept_views.forget()


from app.core.config import settings
from app.services import elevation_files, osm_files, places, trail_tiles
from app.api.deps import get_current_user, get_current_admin_user, get_optional_user
from app.models.models import SOURCE_MANUAL, Activity, User


@pytest.fixture(autouse=True)
def strava_keys(monkeypatch):
    """Strava is off without keys. Tests that need it off take these away."""
    monkeypatch.setattr(settings, "STRAVA_CLIENT_ID", "test-client")
    monkeypatch.setattr(settings, "STRAVA_CLIENT_SECRET", "test-secret")


@pytest.fixture(name="client")
def client_fixture(session: Session):
    def get_session_override():
        return session

    def mock_get_current_user():
        # Return the first user added to the session, or a dummy one
        for user in session.info["added_users"]:
            state = inspect(user)
            if state.pending:
                session.flush()
            if state.persistent:
                return user
        all_users = session.exec(select(User)).all()
        if all_users:
            user = all_users[0]
            return user

        user = User(
            display_name="Test User",
            id=uuid.uuid4(),
            username=f"testuser_{uuid.uuid4().hex[:8]}",
        )
        session.add(user)
        session.flush()
        return user

    def mock_get_current_admin_user():
        user = mock_get_current_user()
        user.is_admin = True
        session.add(user)
        session.flush()
        return user

    app.dependency_overrides[get_session] = get_session_override
    app.dependency_overrides[get_current_user] = mock_get_current_user
    app.dependency_overrides[get_optional_user] = lambda: app.dependency_overrides[
        get_current_user
    ]()
    app.dependency_overrides[get_current_admin_user] = mock_get_current_admin_user

    client = TestClient(app)
    yield client
    app.dependency_overrides.clear()


def add_hike(session, user_id, route_id, **fields):
    """A hand-logged hike: ratings only count while there is one."""
    activity = Activity(
        user_id=user_id, canonical_route_id=route_id, source=SOURCE_MANUAL, **fields
    )
    session.add(activity)
    session.flush()
    return activity
