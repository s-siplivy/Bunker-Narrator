"""User accounts."""

import secrets
import sqlite3
from dataclasses import dataclass

from app.core.security import hash_password, verify_password

MIN_PASSWORD_LENGTH = 8


@dataclass(frozen=True)
class User:
    """An account, without its password hash."""

    id: int
    name: str
    is_admin: bool
    login_key: str


def any_user_exists(conn: sqlite3.Connection) -> bool:
    """Tell whether the first start is over."""
    return conn.execute("SELECT 1 FROM users LIMIT 1").fetchone() is not None


def create_first_admin(conn: sqlite3.Connection, name: str, password: str) -> bool:
    """Create the admin of a fresh installation; False when a user already exists."""
    # One statement checks and inserts, so of two simultaneous requests only one succeeds.
    cursor = conn.execute(
        "INSERT INTO users (name, password_hash, is_admin, login_key)"
        " SELECT ?, ?, 1, ? WHERE NOT EXISTS (SELECT 1 FROM users)",
        (name, hash_password(password), _new_login_key()),
    )
    return cursor.rowcount == 1


def create_user(conn: sqlite3.Connection, name: str, password: str, is_admin: bool) -> bool:
    """Add a user; False when the name is taken."""
    cursor = conn.execute(
        "INSERT INTO users (name, password_hash, is_admin, login_key) VALUES (?, ?, ?, ?)"
        " ON CONFLICT (name) DO NOTHING",
        (name, hash_password(password), is_admin, _new_login_key()),
    )
    return cursor.rowcount == 1


def delete_user(conn: sqlite3.Connection, user_id: int, heir_id: int) -> bool:
    """Delete a user and hand the sessions over to another user, who must be an admin.

    So at least one admin always remains. False when nothing was deleted.
    """
    if user_id == heir_id:
        return False
    # Checked again here: two admins may delete each other at the same moment.
    is_admin = "EXISTS (SELECT 1 FROM users WHERE id = ? AND is_admin)"
    conn.execute(
        f"UPDATE sessions SET user_id = ? WHERE user_id = ? AND {is_admin}",
        (heir_id, user_id, heir_id),
    )
    cursor = conn.execute(f"DELETE FROM users WHERE id = ? AND {is_admin}", (user_id, heir_id))
    return cursor.rowcount == 1


def get_user(conn: sqlite3.Connection, user_id: int) -> User | None:
    """Find a user by id."""
    return _to_user(conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone())


def check_login(conn: sqlite3.Connection, name: str, password: str) -> User | None:
    """Return the user when the name and the password match."""
    row = conn.execute("SELECT * FROM users WHERE name = ?", (name,)).fetchone()
    if row is None:
        hash_password(password)  # takes as long as a check, so the time does not reveal names
        return None
    return _to_user(row) if verify_password(password, row["password_hash"]) else None


def set_password(conn: sqlite3.Connection, name: str, password: str) -> bool:
    """Change a password and end all logins of the user; False when there is no such user."""
    cursor = conn.execute(
        "UPDATE users SET password_hash = ?, login_key = ? WHERE name = ?",
        (hash_password(password), _new_login_key(), name),
    )
    return cursor.rowcount == 1


def list_users(conn: sqlite3.Connection) -> list[User]:
    """List all users by name."""
    rows = conn.execute("SELECT * FROM users ORDER BY name").fetchall()
    return [user for row in rows if (user := _to_user(row))]


def user_names(conn: sqlite3.Connection) -> list[str]:
    """List all user names."""
    return [user.name for user in list_users(conn)]


def _new_login_key() -> str:
    return secrets.token_hex(16)


def _to_user(row: sqlite3.Row | None) -> User | None:
    if row is None:
        return None
    return User(row["id"], row["name"], bool(row["is_admin"]), row["login_key"])
