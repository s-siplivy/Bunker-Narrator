"""Stored game sessions. The state is opaque JSON here; its model lives in the pipeline."""

import sqlite3
from dataclasses import dataclass
from enum import StrEnum

from app.core.users import User


class Status(StrEnum):
    UPLOADING = "uploading"  # the photos are still being stored; the worker keeps off
    RECOGNIZING = "recognizing"
    REVIEW = "review"  # waits for the user
    GENERATING = "generating"
    FAILED = "failed"  # the generation stopped and can be continued
    DONE = "done"


@dataclass(frozen=True)
class Session:
    """One row. Every save raises the revision, which reveals outdated copies."""

    id: int
    user_id: int
    author: str
    created_at: str  # UTC
    status: Status
    state: str
    revision: int
    attempts: int


_SELECT = """
    SELECT sessions.id, user_id, users.name AS author, created_at, status, state, revision, attempts
    FROM sessions JOIN users ON users.id = user_id
"""


def list_sessions(conn: sqlite3.Connection, user: User) -> list[Session]:
    """List sessions, newest first: an admin sees all, other users see their own."""
    rows = conn.execute(
        f"{_SELECT} WHERE ? OR user_id = ? ORDER BY sessions.id DESC", (user.is_admin, user.id)
    )
    return [_to_session(row) for row in rows]


def get_session(conn: sqlite3.Connection, session_id: int, user: User) -> Session | None:
    """Find a session; None also when the user may not see it."""
    row = conn.execute(
        f"{_SELECT} WHERE sessions.id = ? AND (? OR user_id = ?)",
        (session_id, user.is_admin, user.id),
    ).fetchone()
    return _to_session(row) if row else None


def create_session(
    conn: sqlite3.Connection, user: User, form_key: str, state: str
) -> tuple[int, bool]:
    """Create an UPLOADING session, or find the one that the same form created before.

    Returns the id and whether the session is new.
    """
    cursor = conn.execute(
        "INSERT INTO sessions (user_id, form_key, status, state) VALUES (?, ?, ?, ?)"
        " ON CONFLICT (form_key) DO NOTHING",
        (user.id, form_key, Status.UPLOADING, state),
    )
    row = conn.execute("SELECT id FROM sessions WHERE form_key = ?", (form_key,)).fetchone()
    return row["id"], cursor.rowcount == 1


def save_session(conn: sqlite3.Connection, session: Session, status: Status, state: str) -> bool:
    """Store the new status and state; False when somebody changed the session in between."""
    cursor = conn.execute(
        "UPDATE sessions SET status = ?, state = ?, revision = revision + 1, attempts = 0"
        " WHERE id = ? AND revision = ?",
        (status, state, session.id, session.revision),
    )
    return cursor.rowcount == 1


def delete_session(conn: sqlite3.Connection, session_id: int) -> None:
    """Delete the row. The files are up to the caller."""
    conn.execute("DELETE FROM sessions WHERE id = ?", (session_id,))


def unfinished_uploads(conn: sqlite3.Connection) -> list[int]:
    """List sessions whose photos were never stored completely."""
    rows = conn.execute("SELECT id FROM sessions WHERE status = ?", (Status.UPLOADING,))
    return [row["id"] for row in rows]


def take_next(conn: sqlite3.Connection) -> Session | None:
    """Return the session whose next stage should run now and count the attempt.

    Recognition goes first: it is short, and somebody is waiting for the review page.
    """
    row = conn.execute(
        f"{_SELECT} WHERE status IN (?, ?) ORDER BY status = ?, sessions.id LIMIT 1",
        (Status.RECOGNIZING, Status.GENERATING, Status.GENERATING),
    ).fetchone()
    if row is None:
        return None
    conn.execute("UPDATE sessions SET attempts = attempts + 1 WHERE id = ?", (row["id"],))
    return _to_session(row)


def _to_session(row: sqlite3.Row) -> Session:
    return Session(**dict(row) | {"status": Status(row["status"])})
