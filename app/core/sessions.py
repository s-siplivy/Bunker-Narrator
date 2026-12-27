"""Stored game sessions."""

import sqlite3

from app.core.users import User


def list_sessions(conn: sqlite3.Connection, user: User) -> list[sqlite3.Row]:
    """List sessions, newest first: an admin sees all, other users see their own."""
    return conn.execute(
        "SELECT id, created_at FROM sessions WHERE ? OR user_id = ? ORDER BY id DESC",
        (user.is_admin, user.id),
    ).fetchall()
