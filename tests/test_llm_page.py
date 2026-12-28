"""LLM settings page."""

import logging

import pytest
from fastapi.testclient import TestClient

from app.core import db
from app.core.config import load_config
from app.core.security import load_secret
from app.core.settings import load_settings
from app.llm.errors import RejectedError
from app.llm.settings import SECTION, LlmSettings, choose_model
from app.web import admin as admin_module

SETUP = {"name": "Анна", "password": "correct horse", "repeat": "correct horse"}
KEY = "sk-ant-secret"


@pytest.fixture
def admin(client: TestClient) -> TestClient:
    """Browser with a logged-in admin."""
    client.post("/setup", data=SETUP)
    return client


def saved() -> LlmSettings:
    """The settings as they are stored."""
    config = load_config()
    with db.connect(config.db_path) as conn:
        return load_settings(conn, load_secret(config), SECTION, LlmSettings)


def test_only_for_admins(client: TestClient) -> None:
    assert client.get("/admin/llm").url.path == "/setup"
    client.post("/setup", data=SETUP)
    assert "/admin/llm" in client.get("/").text
    with db.connect(load_config().db_path) as conn:
        conn.execute("UPDATE users SET is_admin = 0")

    assert "/admin/llm" not in client.get("/").text
    assert client.get("/admin/llm").status_code == 403
    assert client.post("/admin/llm", data={"provider": "demo"}).status_code == 403
    assert client.post("/admin/llm/test").status_code == 403
    assert saved().provider == "claude"


def test_key_is_saved_kept_and_removed_but_never_shown(admin: TestClient) -> None:
    form = {"provider": "claude", "claude_model": "claude-sonnet-5-6"}

    page = admin.post("/admin/llm", data=form | {"claude_key": f" {KEY} "})
    assert "Сохранено" in page.text and "claude-sonnet-5-6" in page.text
    assert KEY not in page.text
    assert saved().claude_key.get_secret_value() == KEY

    admin.post("/admin/llm", data=form | {"claude_key": "", "claude_model": ""})
    assert saved().claude_key.get_secret_value() == KEY
    assert saved().claude_model == "claude-opus-5-6"

    admin.post("/admin/llm", data=form | {"claude_forget": "1"})
    assert saved().claude_key.get_secret_value() == ""


@pytest.mark.parametrize(
    "changes", [{"claude_key": "ключ-по-русски"}, {"claude_key": KEY, "provider": "unknown"}]
)
def test_invalid_form_does_not_show_the_key(
    admin: TestClient, changes: dict[str, str], caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)

    page = admin.post("/admin/llm", data={"provider": "claude"} | changes)

    assert page.status_code == 400 and "Не сохранено" in page.text
    assert changes["claude_key"] not in page.text + caplog.text
    assert saved() == LlmSettings()


def test_connection_test(admin: TestClient) -> None:
    page = admin.post("/admin/llm/test", data={"provider": "claude"})
    assert "Ключ API не задан" in page.text
    # The result has an address of its own, so that the page can be opened again.
    assert page.url.path == "/admin/llm" and "Связь есть" not in page.text
    assert "проверка не прошла" not in admin.get("/admin/llm?failed=<b>").text

    # What was just typed is saved first, so it is what the test uses.
    page = admin.post("/admin/llm/test", data={"provider": "demo", "claude_key": KEY})

    assert "Связь есть" in page.text and KEY not in page.text
    assert saved().provider == "demo" and saved().claude_key.get_secret_value() == KEY


def test_models_of_stages(admin: TestClient) -> None:
    kinds = ("recognition", "events", "assessment", "stories")
    # Settings from before the stages had models of their own.
    config = load_config()
    with db.connect(config.db_path) as conn:
        conn.execute("INSERT INTO settings VALUES (?, 'claude_model', '\"main\"')", (SECTION,))
    defaults = ["claude-haiku-5-5", "claude-sonnet-5-6", "main", "main"]
    assert [choose_model(saved(), kind) for kind in kinds] == defaults
    assert 'name="claude_recognition" value="claude-haiku-5-5"' in admin.get("/admin/llm").text

    form = {"provider": "claude", "claude_model": "main", "openai_events": "other"}
    page = admin.post("/admin/llm", data=form | {"claude_recognition": "", "claude_events": " e "})
    assert 'name="claude_recognition" value=""' in page.text
    assert [choose_model(saved(), kind) for kind in kinds] == ["main", "e", "main", "main"]
    for model in ("main", "e", "other"):
        assert f"{model}: цена не задана" in page.text


def test_connection_test_asks_every_model_once(
    admin: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    asked = []

    def check(provider) -> None:
        asked.append(provider.model)
        if provider.model == "typo":
            raise RejectedError

    monkeypatch.setattr(admin_module, "check_connection", check)
    form = {"provider": "claude", "claude_key": KEY, "claude_model": "main", "openai_events": "x"}

    page = admin.post("/admin/llm/test", data=form | {"claude_recognition": "photos"})
    assert "Связь есть" in page.text and sorted(asked) == ["main", "photos"]

    page = admin.post("/admin/llm/test", data=form | {"claude_recognition": "typo"})
    assert "проверка не прошла (typo). Сервис отклонил запрос" in page.text
