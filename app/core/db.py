"""SQLite access: short-lived connections and schema migrations."""

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

# One entry per schema version. Append new entries; never edit one that was released.
MIGRATIONS: tuple[tuple[str, ...], ...] = (
    (
        # login_key is part of the login cookie; changing it ends every login of the user.
        """
        CREATE TABLE users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL UNIQUE,
            password_hash TEXT NOT NULL,
            is_admin INTEGER NOT NULL,
            login_key TEXT NOT NULL
        )
        """,
        """
        CREATE TABLE settings (
            section TEXT NOT NULL,
            name TEXT NOT NULL,
            value TEXT NOT NULL,
            PRIMARY KEY (section, name)
        )
        """,
        """
        CREATE TABLE sessions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL REFERENCES users (id),
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
        """,
    ),
    ("CREATE TABLE llm_cache (key TEXT PRIMARY KEY, answer TEXT NOT NULL)",),
    (
        # Nothing could create a session before this version, so the old table is empty.
        "DROP TABLE sessions",
        # form_key identifies one filled-in form, so that sending it twice creates one session.
        # attempts counts the starts of the current stage that never came to an end.
        """
        CREATE TABLE sessions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL REFERENCES users (id),
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            form_key TEXT NOT NULL UNIQUE,
            status TEXT NOT NULL,
            state TEXT NOT NULL,
            revision INTEGER NOT NULL DEFAULT 0,
            attempts INTEGER NOT NULL DEFAULT 0
        )
        """,
    ),
    (
        # One row for every answer of an LLM that is billed. price is the JSON of the prices at that
        # time, so that new prices do not change old games; NULL when the model had none.
        """
        CREATE TABLE llm_usage (
            id INTEGER PRIMARY KEY,
            session_id INTEGER NOT NULL REFERENCES sessions (id) ON DELETE CASCADE,
            stage TEXT NOT NULL,
            model TEXT NOT NULL,
            input INTEGER NOT NULL,
            cache_read INTEGER NOT NULL,
            cache_write INTEGER NOT NULL,
            output INTEGER NOT NULL,
            price TEXT
        )
        """,
    ),
)


@contextmanager
def connect(path: Path) -> Iterator[sqlite3.Connection]:
    """Open a connection for one unit of work: commit on success, roll back on error, close.

    Every thread opens its own connection, so request handlers and the worker never share one.
    Keep the block short: do not hold it open during an LLM call or speech synthesis.
    """
    conn = sqlite3.connect(path, timeout=10, isolation_level="IMMEDIATE")
    try:
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        with conn:
            yield conn
    finally:
        conn.close()


def init_db(path: Path) -> None:
    """Create the database or bring its schema up to date."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with connect(path) as conn:
        # WAL lets pages read while the worker writes. The mode is stored in the file.
        conn.execute("PRAGMA journal_mode = WAL")
        conn.execute("BEGIN IMMEDIATE")
        version = conn.execute("PRAGMA user_version").fetchone()[0]
        for statements in MIGRATIONS[version:]:
            for statement in statements:
                conn.execute(statement)
        conn.execute(f"PRAGMA user_version = {max(version, len(MIGRATIONS))}")
