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
    DELETED = "deleted"  # nobody sees it; the worker removes the files, then the row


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
    WHERE status != 'deleted'
"""


def list_sessions(conn: sqlite3.Connection, user: User) -> list[Session]:
    """List sessions, newest first: an admin sees all, other users see their own."""
    rows = conn.execute(
        f"{_SELECT} AND (? OR user_id = ?) ORDER BY sessions.id DESC", (user.is_admin, user.id)
    )
    return [_to_session(row) for row in rows]


def get_session(conn: sqlite3.Connection, session_id: int, user: User) -> Session | None:
    """Find a session; None also when the user may not see it."""
    row = conn.execute(
        f"{_SELECT} AND sessions.id = ? AND (? OR user_id = ?)",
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
    """Hide the session for good. The worker frees its files: wake it afterwards.

    The new revision makes every save fail that is still on its way.
    """
    _delete_where(conn, "id = ?", session_id)


def delete_unfinished_uploads(conn: sqlite3.Connection) -> None:
    """Delete the sessions whose photos were never stored completely."""
    _delete_where(conn, "status = ?", Status.UPLOADING)


def deleted_sessions(conn: sqlite3.Connection) -> list[int]:
    """List deleted sessions whose files may still exist."""
    rows = conn.execute("SELECT id FROM sessions WHERE status = ?", (Status.DELETED,))
    return [row["id"] for row in rows]


def forget_session(conn: sqlite3.Connection, session_id: int) -> None:
    """Remove the row of a deleted session once its files are gone."""
    conn.execute("DELETE FROM sessions WHERE id = ? AND status = ?", (session_id, Status.DELETED))


def find_state(conn: sqlite3.Connection, session_id: int) -> str | None:
    """Return the saved state of a session; None when it is gone."""
    row = conn.execute(f"{_SELECT} AND sessions.id = ?", (session_id,)).fetchone()
    return row["state"] if row else None


def take_next(conn: sqlite3.Connection) -> Session | None:
    """Return the session whose next stage should run now and count the attempt.

    Recognition goes first: it is short, and somebody is waiting for the review page.
    """
    row = conn.execute(
        f"{_SELECT} AND status IN (?, ?) ORDER BY status = ?, sessions.id LIMIT 1",
        (Status.RECOGNIZING, Status.GENERATING, Status.GENERATING),
    ).fetchone()
    if row is None:
        return None
    conn.execute("UPDATE sessions SET attempts = attempts + 1 WHERE id = ?", (row["id"],))
    return _to_session(row)


def reset_attempts(conn: sqlite3.Connection) -> None:
    """Forget the attempts that were counted for stages still to be finished."""
    conn.execute("UPDATE sessions SET attempts = 0")


def _delete_where(conn: sqlite3.Connection, condition: str, value: object) -> None:
    # The form key is given up, so that the same form can be sent again after an error.
    conn.execute(
        "UPDATE sessions SET status = ?, form_key = hex(randomblob(16)), revision = revision + 1"
        f" WHERE {condition}",
        (Status.DELETED, value),
    )


def _to_session(row: sqlite3.Row) -> Session:
    return Session(**dict(row) | {"status": Status(row["status"])})
