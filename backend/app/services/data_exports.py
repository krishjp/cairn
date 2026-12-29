"""
A download of one's data takes longer the more there is, so it is made after the
request is answered, one at a time, and waits to be collected.
"""

import gzip
import json
import logging
import threading
import uuid
from datetime import datetime, timedelta
from typing import Optional

from fastapi.encoders import jsonable_encoder
from sqlalchemy.dialects.postgresql import insert
from sqlmodel import Session, delete, update

from app.models.models import DataExport, User
from app.services.account_data import export_account

# It holds everything about someone, so not for long
KEPT_FOR = timedelta(days=1)
# One not made by then was lost, such as to a restart
GIVEN_UP_AFTER = timedelta(minutes=10)

_one_at_a_time = threading.Semaphore(1)


def state_of(user_id: uuid.UUID, session: Session) -> dict:
    session.exec(
        delete(DataExport).where(DataExport.ready_at < datetime.utcnow() - KEPT_FOR)
    )
    session.commit()
    export = session.get(DataExport, user_id, populate_existing=True)
    state = {"status": "none", "expires_at": None}
    if not export:
        return state
    if export.ready_at:
        expires = export.ready_at + KEPT_FOR
        return {"status": "ready", "expires_at": f"{expires.isoformat()}Z"}
    lost = export.requested_at < datetime.utcnow() - GIVEN_UP_AFTER
    state["status"] = "failed" if export.failed or lost else "preparing"
    return state


def queue_export(user_id: uuid.UUID, session: Session) -> Optional[datetime]:
    """When a new one was asked for, or None if one is being made already."""
    if state_of(user_id, session)["status"] == "preparing":
        return None
    asked = datetime.utcnow()
    fresh = {"requested_at": asked, "ready_at": None, "failed": False, "data": None}
    session.exec(
        insert(DataExport)
        .values(user_id=user_id, **fresh)
        .on_conflict_do_update(index_elements=["user_id"], set_=fresh)
    )
    session.commit()
    return asked


def build_export(user_id: uuid.UUID, asked: datetime, bind) -> None:
    # One asked for again since is left to the newer request
    this = (DataExport.user_id == user_id, DataExport.requested_at == asked)
    with _one_at_a_time, Session(bind) as session:
        try:
            user = session.get(User, user_id)
            if not user:
                return
            text = json.dumps(jsonable_encoder(export_account(user, session)))
            values = {
                "data": gzip.compress(text.encode()),
                "ready_at": datetime.utcnow(),
            }
        except Exception:
            logging.exception("Couldn't prepare a download of someone's data")
            session.rollback()
            values = {"failed": True}
        session.exec(update(DataExport).where(*this).values(**values))
        session.commit()


def collect(user_id: uuid.UUID, session: Session) -> Optional[bytes]:
    if state_of(user_id, session)["status"] != "ready":
        return None
    return gzip.decompress(session.get(DataExport, user_id).data)
