"""Configuration from environment variables and the local .env file."""

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import dotenv_values

REPO_ROOT = Path(__file__).resolve().parents[2]
ENV_FILE = REPO_ROOT / ".env"


@dataclass(frozen=True)
class Config:
    """Where the data lives and which secret protects it."""

    data_dir: Path
    secret_key: str | None = field(default=None, repr=False)

    @property
    def db_path(self) -> Path:
        """SQLite database file."""
        return self.data_dir / "bunker.db"

    @property
    def secret_file(self) -> Path:
        """Generated secret, used when BUNKER_SECRET_KEY is not set."""
        return self.data_dir / "secret.key"

    @property
    def models_dir(self) -> Path:
        """Voice models, downloaded by the app."""
        return self.data_dir / "models"

    @property
    def sessions_dir(self) -> Path:
        """One directory for each game session."""
        return self.data_dir / "sessions"

    def session_dir(self, session_id: int) -> Path:
        """Files of one game session."""
        return self.sessions_dir / str(session_id)


def load_config() -> Config:
    """Read the configuration. The real environment wins over .env; empty means not set."""
    file_values = dotenv_values(ENV_FILE, interpolate=False)

    def read(name: str) -> str | None:
        for value in (os.environ.get(name), file_values.get(name)):
            if value and value.strip():
                return value.strip()
        return None

    # A relative path counts from the repository, not from the current directory.
    return Config(
        data_dir=REPO_ROOT / (read("BUNKER_DATA_DIR") or "data"),
        secret_key=read("BUNKER_SECRET_KEY"),
    )
