"""Admin pages: LLM settings and cache, instructions, defaults of a new game, session history."""

from contextlib import suppress
from pathlib import Path
from typing import Annotated, Any

from fastapi import APIRouter, Form, Request, Response
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, SecretStr, ValidationError

from app.core import db, sessions
from app.core.settings import load_settings, save_settings
from app.game.settings import GameSettings
from app.llm.cache import cache_size, clear_cache
from app.llm.errors import LlmError
from app.llm.settings import SECTION, SERVICES, LlmSettings, create_provider
from app.llm.stages import check_connection
from app.pipeline.lengths import LENGTHS
from app.pipeline.settings import (
    INSTRUCTIONS_SECTION,
    NEW_GAME_SECTION,
    Instructions,
    NewGameDefaults,
)
from app.web import forms
from app.web.auth import AdminUser
from app.web.forms import UploadForm
from app.web.sessions import STATUS_LABELS
from app.web.templating import templates

router = APIRouter(prefix="/admin")

TEST_TIMEOUT = 30.0  # seconds; somebody is waiting for the page
SAVED = "Сохранено."
INSTRUCTION_LABELS = {
    "events": "События",
    "assessment": "Оценка карт, в том числе в финале",
    "stories": "Истории",
}


class LlmForm(BaseModel):
    """The form as sent. Everything is optional text, so that parsing cannot fail."""

    provider: str = ""
    claude_model: str = ""
    claude_key: SecretStr = SecretStr("")
    claude_forget: str = ""
    openai_model: str = ""
    openai_key: SecretStr = SecretStr("")
    openai_forget: str = ""
    gemini_model: str = ""
    gemini_key: SecretStr = SecretStr("")
    gemini_forget: str = ""


@router.get("/llm")
def llm_page(request: Request, user: AdminUser, saved: bool = False) -> Response:
    """Show the LLM settings."""
    return _llm_page(request, user, notice=SAVED if saved else "")


@router.post("/llm")
def save_llm(request: Request, user: AdminUser, form: Annotated[LlmForm, Form()]) -> Response:
    """Save the LLM settings."""
    if error := _store_llm(request, form):
        return _llm_page(request, user, error=error)
    return RedirectResponse("/admin/llm?saved=1", status_code=303)


@router.post("/llm/test")
def test_llm(request: Request, user: AdminUser, form: Annotated[LlmForm, Form()]) -> Response:
    """Save the LLM settings, then send one tiny request with them and show the result."""
    if error := _store_llm(request, form):
        return _llm_page(request, user, error=error)
    settings = _load(request, SECTION, LlmSettings)
    try:
        check_connection(create_provider(settings, TEST_TIMEOUT))
    except LlmError as error:
        return _llm_page(request, user, error=f"Сохранено, но проверка не прошла. {error}")
    return _llm_page(request, user, notice=f"{SAVED} Связь есть, модель отвечает.")


def _store_llm(request: Request, form: LlmForm) -> str:
    """Save the form; an empty key field keeps the saved key. Returns an error in Russian."""
    changes: dict[str, object] = {"provider": form.provider}
    for name, service in SERVICES.items():
        changes[f"{name}_model"] = getattr(form, f"{name}_model").strip() or service.models[0]
        key = getattr(form, f"{name}_key").get_secret_value().strip()
        if getattr(form, f"{name}_forget"):
            changes[f"{name}_key"] = SecretStr("")
        elif key:
            changes[f"{name}_key"] = SecretStr(key)
    try:
        _save(request, SECTION, LlmSettings, changes)
    except ValidationError as error:
        # Only the field names: the rest of the error may repeat the input.
        fields = {str(e["loc"][0]) for e in error.errors(include_input=False) if e["loc"]}
        bad_keys = [s.label for name, s in SERVICES.items() if f"{name}_key" in fields]
        return (
            f"Не сохранено. В ключе есть недопустимые символы: {', '.join(bad_keys)}."
            if bad_keys
            else "Не сохранено. Проверьте выбранный сервис."
        )
    return ""


@router.post("/llm/clear-cache")
def forget_answers(request: Request, user: AdminUser) -> Response:
    """Clear the cache of recognised photos."""
    clear_cache(request.app.state.config.db_path)
    return _llm_page(request, user, notice="Кэш очищен.")


@router.get("/instructions")
def instructions_page(request: Request, user: AdminUser, saved: bool = False) -> Response:
    """Show the additions to the prompts."""
    context = {
        "labels": INSTRUCTION_LABELS,
        "values": _load(request, INSTRUCTIONS_SECTION, Instructions).model_dump(),
        "max_length": forms.MAX_LONG_TEXT,
        "notice": SAVED if saved else "",
    }
    return _page(request, user, "instructions.html", context)


@router.post("/instructions")
def save_instructions(request: Request, user: AdminUser, form: UploadForm) -> Response:
    """Save the additions to the prompts."""
    changes = {
        name: forms.read_text(form, name, forms.MAX_LONG_TEXT) for name in INSTRUCTION_LABELS
    }
    _save(request, INSTRUCTIONS_SECTION, Instructions, changes)
    return RedirectResponse("/admin/instructions?saved=1", status_code=303)


@router.get("/new-game")
def new_game_page(request: Request, user: AdminUser, saved: bool = False) -> Response:
    """Show the defaults of a new game."""
    return _new_game_page(request, user, notice=SAVED if saved else "")


@router.post("/new-game")
def save_new_game(request: Request, user: AdminUser, form: UploadForm) -> Response:
    """Save the defaults of a new game. An empty field brings back the standard value."""
    settings, errors = forms.read_game_settings(form, GameSettings())
    if errors:
        return _new_game_page(request, user, form, errors)
    changes: dict[str, Any] = {"settings": settings}
    if (length := forms.read_text(form, "length")) in LENGTHS:
        changes["length"] = length
    _save(request, NEW_GAME_SECTION, NewGameDefaults, changes)
    return RedirectResponse("/admin/new-game?saved=1", status_code=303)


@router.get("/sessions")
def history(request: Request, user: AdminUser) -> Response:
    """Show all sessions with the space they take."""
    config = request.app.state.config
    with db.connect(config.db_path) as conn:
        found = sessions.list_sessions(conn, user)
    sizes = {session.id: _size(config.session_dir(session.id)) for session in found}
    context = {"sessions": found, "sizes": sizes, "labels": STATUS_LABELS}
    return _page(request, user, "history.html", context)


def _size(directory: Path) -> int:
    total = 0
    with suppress(OSError):  # no files yet, or they are being deleted right now
        for path in directory.iterdir():
            total += path.stat().st_size
    return total


def _load[M: BaseModel](request: Request, section: str, model: type[M]) -> M:
    with db.connect(request.app.state.config.db_path) as conn:
        return load_settings(conn, request.app.state.secret, section, model)


def _save(request: Request, section: str, model: type[BaseModel], changes: dict[str, Any]) -> None:
    with db.connect(request.app.state.config.db_path) as conn:
        save_settings(conn, request.app.state.secret, section, model, changes)


def _page(
    request: Request, user: AdminUser, template: str, context: dict[str, Any], status: int = 200
) -> Response:
    return templates.TemplateResponse(
        request, template, context | {"user": user}, status_code=status
    )


def _new_game_page(
    request: Request,
    user: AdminUser,
    form: UploadForm | None = None,
    errors: list[str] | None = None,
    notice: str = "",
) -> Response:
    defaults = _load(request, NEW_GAME_SECTION, NewGameDefaults)
    sent_length = forms.read_text(form, "length") if form else ""
    context = {
        "lengths": LENGTHS,
        "length": sent_length or defaults.length,
        "setting_labels": forms.NUMBER_LABELS,
        "setting_limits": forms.number_limits(),
        "setting_values": forms.setting_values(defaults.settings, form),
        "standard": GameSettings().model_dump(),
        "errors": errors or [],
        "notice": notice,
    }
    return _page(request, user, "new_game.html", context, 400 if errors else 200)


def _llm_page(request: Request, user: AdminUser, notice: str = "", error: str = "") -> Response:
    settings = _load(request, SECTION, LlmSettings)
    cached_answers, cached_bytes = cache_size(request.app.state.config.db_path)
    services = [
        {
            "name": name,
            "label": service.label,
            "models": service.models,
            "model": getattr(settings, f"{name}_model"),
            "has_key": bool(getattr(settings, f"{name}_key").get_secret_value()),
        }
        for name, service in SERVICES.items()
    ]
    context = {
        "provider": settings.provider,
        "services": services,
        "cached_answers": cached_answers,
        "cached_bytes": cached_bytes,
        "notice": notice,
        "error": error,
    }
    return _page(request, user, "llm.html", context, 400 if error else 200)
