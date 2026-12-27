"""Admin pages: LLM settings."""

from typing import Annotated

from fastapi import APIRouter, Form, Request, Response
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, SecretStr, ValidationError

from app.core import db
from app.core.settings import load_settings, save_settings
from app.llm.errors import LlmError
from app.llm.settings import SECTION, SERVICES, LlmSettings, create_provider
from app.llm.stages import check_connection
from app.web.auth import AdminUser
from app.web.templating import templates

router = APIRouter(prefix="/admin")

TEST_TIMEOUT = 30.0  # seconds; somebody is waiting for the page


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
    return _llm_page(request, user, notice="Сохранено." if saved else "")


@router.post("/llm")
def save_llm(request: Request, user: AdminUser, form: Annotated[LlmForm, Form()]) -> Response:
    """Save the LLM settings. An empty key field keeps the saved key."""
    changes: dict[str, object] = {"provider": form.provider}
    for name, service in SERVICES.items():
        changes[f"{name}_model"] = getattr(form, f"{name}_model").strip() or service.models[0]
        key = getattr(form, f"{name}_key").get_secret_value().strip()
        if getattr(form, f"{name}_forget"):
            changes[f"{name}_key"] = SecretStr("")
        elif key:
            changes[f"{name}_key"] = SecretStr(key)
    try:
        with db.connect(request.app.state.config.db_path) as conn:
            save_settings(conn, request.app.state.secret, SECTION, LlmSettings, changes)
    except ValidationError as error:
        # Only the field names: the rest of the error may repeat the input.
        fields = {str(e["loc"][0]) for e in error.errors(include_input=False) if e["loc"]}
        bad_keys = [s.label for name, s in SERVICES.items() if f"{name}_key" in fields]
        text = (
            f"Не сохранено. В ключе есть недопустимые символы: {', '.join(bad_keys)}."
            if bad_keys
            else "Не сохранено. Проверьте выбранный сервис."
        )
        return _llm_page(request, user, error=text)
    return RedirectResponse("/admin/llm?saved=1", status_code=303)


@router.post("/llm/test")
def test_llm(request: Request, user: AdminUser) -> Response:
    """Send one tiny request with the saved settings and show the result."""
    settings = _load(request)
    try:
        check_connection(create_provider(settings, TEST_TIMEOUT))
    except LlmError as error:
        return _llm_page(request, user, error=f"Проверка не прошла. {error}")
    return _llm_page(request, user, notice="Связь есть, модель отвечает.")


def _load(request: Request) -> LlmSettings:
    with db.connect(request.app.state.config.db_path) as conn:
        return load_settings(conn, request.app.state.secret, SECTION, LlmSettings)


def _llm_page(request: Request, user: AdminUser, notice: str = "", error: str = "") -> Response:
    settings = _load(request)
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
        "user": user,
        "provider": settings.provider,
        "services": services,
        "notice": notice,
        "error": error,
    }
    status_code = 400 if error else 200
    return templates.TemplateResponse(request, "llm.html", context, status_code=status_code)
