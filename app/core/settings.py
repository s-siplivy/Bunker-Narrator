"""Settings store: typed sections on top of the settings table.

A section is a Pydantic model that lives next to the code it configures. The model holds the types
and the defaults, and every field needs a default. Fields of type SecretStr (not Optional) are
stored encrypted.
"""

import json
import sqlite3
from typing import Any

from pydantic import BaseModel, SecretStr

from app.core.security import decrypt, encrypt


def load_settings[M: BaseModel](
    conn: sqlite3.Connection, secret: bytes, section: str, model: type[M]
) -> M:
    """Return the section with defaults for everything that is not stored.

    A secret that cannot be decrypted counts as not stored.
    """
    return model.model_validate(_stored_values(conn, secret, section, model))


def save_settings(
    conn: sqlite3.Connection,
    secret: bytes,
    section: str,
    model: type[BaseModel],
    changes: dict[str, Any],
) -> None:
    """Validate the section with the changes applied, then store only the changed fields.

    Raises pydantic.ValidationError and stores nothing when the result is not valid.
    """
    # Wrapped before validation, because a validation error prints its input.
    changes = {
        name: SecretStr(value) if _is_secret(model, name) and isinstance(value, str) else value
        for name, value in changes.items()
    }
    values = model.model_validate(_stored_values(conn, secret, section, model) | changes)
    for name in changes.keys() & model.model_fields.keys():
        value = getattr(values, name)
        if isinstance(value, SecretStr):
            stored = encrypt(secret, value.get_secret_value())
        else:
            stored = json.dumps(values.model_dump(mode="json", include={name})[name])
        conn.execute(
            "INSERT INTO settings (section, name, value) VALUES (?, ?, ?)"
            " ON CONFLICT (section, name) DO UPDATE SET value = excluded.value",
            (section, name, stored),
        )


def _stored_values(
    conn: sqlite3.Connection, secret: bytes, section: str, model: type[BaseModel]
) -> dict[str, Any]:
    values: dict[str, Any] = {}
    for name, stored in conn.execute(
        "SELECT name, value FROM settings WHERE section = ?", (section,)
    ):
        if name not in model.model_fields:
            continue
        if not _is_secret(model, name):
            values[name] = json.loads(stored)
        elif (text := decrypt(secret, stored)) is not None:
            values[name] = SecretStr(text)
    return values


def _is_secret(model: type[BaseModel], name: str) -> bool:
    field = model.model_fields.get(name)
    return field is not None and field.annotation is SecretStr
