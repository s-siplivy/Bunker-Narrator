"""Configuration, secret, encryption and the settings store."""

from pathlib import Path

import pytest
from pydantic import BaseModel, Field, SecretStr, ValidationError, model_validator

from app.core import config, db
from app.core.config import load_config
from app.core.security import decrypt, derive_key, encrypt, load_secret
from app.core.settings import load_settings, save_settings


class Example(BaseModel):
    """A settings section as a feature would define it."""

    count: int = Field(default=5, ge=1)
    api_key: SecretStr = SecretStr("")

    @model_validator(mode="after")
    def check_count(self) -> "Example":
        """Fail for the whole model, so that the error prints all its input."""
        if self.count == 13:
            raise ValueError("unlucky")
        return self


def test_environment_wins_over_env_file_and_empty_is_not_set(
    data_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config.ENV_FILE.write_text("BUNKER_DATA_DIR=other\nBUNKER_SECRET_KEY=from-file\n")
    monkeypatch.setenv("BUNKER_SECRET_KEY", "")

    loaded = load_config()

    assert loaded.data_dir == data_dir
    assert loaded.secret_key == "from-file"


def test_missing_secret_is_created_once() -> None:
    loaded = load_config()

    secret = load_secret(loaded)

    assert len(secret) >= 32
    assert loaded.secret_file.read_bytes() == secret
    assert load_secret(loaded) == secret


def test_encryption() -> None:
    token = encrypt(b"any text", "sk-123")

    assert "sk-123" not in token
    assert decrypt(b"any text", token) == "sk-123"
    assert decrypt(b"another secret", token) is None
    assert derive_key(b"any text", "encryption") != derive_key(b"any text", "cookies")


def test_settings_defaults_changes_and_lost_secret() -> None:
    path = load_config().db_path
    db.init_db(path)
    with db.connect(path) as conn:
        assert load_settings(conn, b"old", "example", Example) == Example()
        save_settings(conn, b"old", "example", Example, {"count": 7, "api_key": "sk-123"})

    with db.connect(path) as conn:
        saved = load_settings(conn, b"old", "example", Example)
        assert (saved.count, saved.api_key.get_secret_value()) == (7, "sk-123")
        assert "sk-123" not in str([tuple(row) for row in conn.execute("SELECT * FROM settings")])

        after_loss = load_settings(conn, b"new", "example", Example)
        assert after_loss == Example(count=7)

        with pytest.raises(ValidationError):
            save_settings(conn, b"new", "example", Example, {"count": 0})


def test_validation_error_does_not_show_api_key() -> None:
    path = load_config().db_path
    db.init_db(path)
    with db.connect(path) as conn:
        save_settings(conn, b"key", "example", Example, {"api_key": "sk-stored"})

        with pytest.raises(ValidationError) as stored:
            save_settings(conn, b"key", "example", Example, {"count": 13})
        with pytest.raises(ValidationError) as passed:
            save_settings(conn, b"key", "example", Example, {"count": 13, "api_key": "sk-new"})

    # The input is printed, but masked.
    assert "api_key" in str(stored.value) and "sk-stored" not in str(stored.value)
    assert "api_key" in str(passed.value) and "sk-new" not in str(passed.value)
