"""Lets one command at a time change many trails, so that two imports can't mix."""

from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy import Connection
from sqlalchemy.exc import DBAPIError
from sqlmodel import func, select

from app.core.db import engine

KEY = func.hashtextextended("trails", 0)


class TrailsBusy(RuntimeError):
    """Another command is changing trails. The message is for whoever started this one."""

    def __init__(self):
        super().__init__(
            "Another import, or add_areas, is changing trails. "
            "Nothing was done. Run this again when that has finished."
        )


@contextmanager
def changing_trails() -> Iterator[Connection]:
    """
    A connection to change trails with, or TrailsBusy if another command has one. The
    database keeps the lock for as long as the connection lives, also between
    transactions, and frees it when a command is killed. It locks no trails: the site
    goes on as usual.
    """
    connection = engine.connect()
    connection.detach()  # Closed at the end, not kept for a request to use
    try:
        if not connection.scalar(select(func.pg_try_advisory_lock(KEY))):
            raise TrailsBusy
        connection.commit()
        try:
            yield connection
        finally:
            try:
                connection.rollback()
                connection.execute(select(func.pg_advisory_unlock(KEY)))
                connection.commit()
            except DBAPIError:  # The database is gone, and the lock with it
                pass
    finally:
        connection.close()


def lock_for_a_moment(connection: Connection) -> None:
    """The same until the transaction ends, which has to be soon."""
    if not connection.scalar(select(func.pg_try_advisory_xact_lock(KEY))):
        raise TrailsBusy
