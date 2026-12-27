"""Shared fixtures."""

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient

from app.core import config, security
from app.main import create_app
from app.speech.silero import SAMPLE_RATE, Say
from app.speech.voices import Voice


@pytest.fixture(autouse=True)
def data_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Keep every test away from the real data directory and the developer's .env."""
    path = tmp_path / "data"
    monkeypatch.setattr(config, "ENV_FILE", tmp_path / ".env")
    monkeypatch.setenv("BUNKER_DATA_DIR", str(path))
    monkeypatch.delenv("BUNKER_SECRET_KEY", raising=False)
    monkeypatch.setattr(security, "SCRYPT_N", 16)  # hashing is slow on purpose
    return path


@pytest.fixture(autouse=True)
def no_disk_sync(monkeypatch: pytest.MonkeyPatch) -> None:
    """Do not wait for the disk after every transaction: that took half of the time of all tests.

    Only a power cut could tell the difference. Transactions, locks and what a new process finds
    after a crash of the app stay the same.
    """
    connect = sqlite3.connect

    def connect_without_sync(*args, **options) -> sqlite3.Connection:
        conn = connect(*args, **options)
        conn.execute("PRAGMA synchronous = OFF")
        return conn

    monkeypatch.setattr(sqlite3, "connect", connect_without_sync)


def hum(text: str, voice: Voice) -> np.ndarray:
    """Stand-in for the speech engine: a tone of 10 ms per letter."""
    t = np.arange(len(text) * SAMPLE_RATE // 100) / SAMPLE_RATE
    return (0.9 * np.sin(2 * np.pi * 200 * t)).astype(np.float32)


@pytest.fixture(autouse=True)
def no_voice_model(monkeypatch: pytest.MonkeyPatch) -> None:
    """No test may download the voice model or load it."""

    @contextmanager
    def open_silero(directory: Path) -> Iterator[Say]:
        yield hum

    monkeypatch.setattr("app.pipeline.generation.open_silero", open_silero)
    monkeypatch.setattr("app.main.prefetch_model", lambda directory: None)


@pytest.fixture
def client() -> TestClient:
    """Browser on a fresh installation. It follows redirects and keeps cookies."""
    return TestClient(create_app())
