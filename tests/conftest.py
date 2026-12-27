"""Shared fixtures."""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.core import config, security
from app.main import create_app


@pytest.fixture(autouse=True)
def data_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Keep every test away from the real data directory and the developer's .env."""
    path = tmp_path / "data"
    monkeypatch.setattr(config, "ENV_FILE", tmp_path / ".env")
    monkeypatch.setenv("BUNKER_DATA_DIR", str(path))
    monkeypatch.delenv("BUNKER_SECRET_KEY", raising=False)
    monkeypatch.setattr(security, "SCRYPT_N", 16)  # hashing is slow on purpose
    return path


@pytest.fixture
def client() -> TestClient:
    """Browser on a fresh installation. It follows redirects and keeps cookies."""
    return TestClient(create_app())
