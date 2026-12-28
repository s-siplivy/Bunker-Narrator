"""Admin pages: LLM settings and cache, instructions, defaults of a new game, session history."""

from collections.abc import Iterable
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
from app.llm.prices import KNOWN_PRICES, PRICES_DATE, Price, find_price
from app.llm.settings import (
    CHEAPER_KINDS,
    SECTION,
    SERVICES,
    STORIES,
    LlmSettings,
    choose_model,
    create_provider,
)
from app.llm.stages import check_connection
from app.pipeline.lengths import LENGTHS
from app.pipeline.settings import (
    INSTRUCTIONS_SECTION,
    NEW_GAME_SECTION,
    Instructions,
    NewGameDefaults,
)
from app.pipeline.usage import Call, fill_missing_prices, load_usage
from app.web import forms
from app.web.auth import AdminUser
from app.web.forms import UploadForm
from app.web.sessions import STATUS_LABELS
from app.web.templating import templates
from app.web.usage import KIND_LABELS, sum_up

router = APIRouter(prefix="/admin")

TEST_TIMEOUT = 30.0  # seconds; somebody is waiting for the page
SAVED = "Сохранено."
# What the address says after a redirect. Only texts of our own get to the page.
LLM_NOTICES = {
    "1": SAVED,
    "cache": "Кэш очищен.",
    "tested": f"{SAVED} Связь есть, все выбранные модели отвечают.",
}
LLM_ERRORS = {error.__name__: error.message for error in (LlmError, *LlmError.__subclasses__())}
INSTRUCTION_LABELS = {
    "events": "События",
    "assessment": "Оценка карт, в том числе в финале",
    "stories": "Истории",
}
PRICE_LABELS = {
    "input": "Вход (запрос)",
    "output": "Выход (ответ и размышления)",
    "cache_read": "Вход из кэша (чтение)",
    "cache_write": "Запись в кэш (если её считают отдельно)",
}


class LlmForm(BaseModel):
    """The form as sent. Everything is optional text, so that parsing cannot fail."""

    provider: str = ""
    claude_model: str = ""
    claude_recognition: str = ""
    claude_events: str = ""
    claude_assessment: str = ""
    claude_key: SecretStr = SecretStr("")
    claude_forget: str = ""
    openai_model: str = ""
    openai_recognition: str = ""
    openai_events: str = ""
    openai_assessment: str = ""
    openai_key: SecretStr = SecretStr("")
    openai_forget: str = ""
    gemini_model: str = ""
    gemini_recognition: str = ""
    gemini_events: str = ""
    gemini_assessment: str = ""
    gemini_key: SecretStr = SecretStr("")
    gemini_forget: str = ""


@router.get("/llm")
def llm_page(
    request: Request, user: AdminUser, saved: str = "", failed: str = "", kind: str = ""
) -> Response:
    """Show the LLM settings. failed and kind tell which error the test met with which model."""
    error = ""
    if failed in LLM_ERRORS:
        model = choose_model(_load(request, SECTION, LlmSettings), kind)
        error = f"Сохранено, но проверка не прошла ({model}). {LLM_ERRORS[failed]}"
    return _llm_page(
        request,
        user,
        notice=LLM_NOTICES.get(saved, ""),
        error=error,
        prices_notice=SAVED if saved == "prices" else "",
    )


@router.post("/llm")
def save_llm(request: Request, user: AdminUser, form: Annotated[LlmForm, Form()]) -> Response:
    """Save the LLM settings."""
    if error := _store_llm(request, form):
        return _llm_page(request, user, error=error)
    return RedirectResponse("/admin/llm?saved=1", status_code=303)


@router.post("/llm/test")
def test_llm(request: Request, user: AdminUser, form: Annotated[LlmForm, Form()]) -> Response:
    """Save the LLM settings, then send one tiny request to every model they use."""
    if error := _store_llm(request, form):
        return _llm_page(request, user, error=error)
    settings = _load(request, SECTION, LlmSettings)
    kinds = {choose_model(settings, kind): kind for kind in (STORIES, *CHEAPER_KINDS)}
    for kind in kinds.values():
        try:
            check_connection(create_provider(settings, kind, TEST_TIMEOUT))
        except LlmError as error:
            address = f"/admin/llm?failed={type(error).__name__}&kind={kind}"
            return RedirectResponse(address, status_code=303)
    return RedirectResponse("/admin/llm?saved=tested", status_code=303)


def _store_llm(request: Request, form: LlmForm) -> str:
    """Save the form; an empty key field keeps the saved key. Returns an error in Russian."""
    keys = [f"{name}_{kind}" for name in SERVICES for kind in CHEAPER_KINDS]
    stage_models = {key: model for key in keys if (model := getattr(form, key).strip())}
    changes: dict[str, object] = {"provider": form.provider, "stage_models": stage_models}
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


@router.post("/llm/prices")
def save_prices(request: Request, user: AdminUser, form: UploadForm) -> Response:
    """Save the prices of the models. An empty field brings back the official price, if any."""
    settings = _load(request, SECTION, LlmSettings)
    prices, bad = dict(settings.prices), []
    for model in _priced_models(settings):
        if f"{model}.input" not in form:  # chosen after the page was opened
            continue
        prices.pop(model, None)
        official = KNOWN_PRICES.get(model)
        values = official.model_dump() if official else {}
        sent = {n: v.replace(",", ".") for n, v in _sent_prices(form, model).items() if v}
        if not sent:
            continue
        try:
            price = Price.model_validate(values | sent)
        except ValidationError:
            bad.append(model)
            continue
        if price != official:
            prices[model] = price
    if bad:
        error = (
            f"Не сохранено. Проверьте цены: {', '.join(bad)}. Нужны числа, цены входа и выхода"
            " обязательны."
        )
        return _llm_page(request, user, prices_error=error, form=form, bad_prices=bad)
    _save(request, SECTION, LlmSettings, {"prices": prices})
    with db.connect(request.app.state.config.db_path) as conn:
        fill_missing_prices(conn, prices)
    return RedirectResponse("/admin/llm?saved=prices#prices", status_code=303)


def _priced_models(settings: LlmSettings) -> list[str]:
    """List the models of the services first, then all others that have a price."""
    return list(dict.fromkeys([*_service_models(settings), *KNOWN_PRICES, *settings.prices]))


def _service_models(settings: LlmSettings) -> list[str]:
    main_models = [getattr(settings, f"{name}_model") for name in SERVICES]
    return [*main_models, *settings.stage_models.values()]


def _sent_prices(form: UploadForm, model: str) -> dict[str, str]:
    return {name: forms.read_text(form, f"{model}.{name}", 12) for name in PRICE_LABELS}


@router.post("/llm/clear-cache")
def forget_answers(request: Request, user: AdminUser) -> Response:
    """Clear the cache of recognised photos."""
    clear_cache(request.app.state.config.db_path)
    return RedirectResponse("/admin/llm?saved=cache", status_code=303)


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
        ids = {session.id for session in found}
        calls = [call for call in load_usage(conn) if call.session_id in ids]
    calls_of: dict[int, list[Call]] = {}
    for call in calls:
        calls_of.setdefault(call.session_id, []).append(call)
    sizes = {session.id: _size(config.session_dir(session.id)) for session in found}
    context = {
        "sessions": found,
        "sizes": sizes,
        "labels": STATUS_LABELS,
        "usages": {number: sum_up(own) for number, own in calls_of.items()},
        "usage_total": sum_up(calls) if calls else "",
    }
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


def _llm_page(
    request: Request,
    user: AdminUser,
    notice: str = "",
    error: str = "",
    prices_notice: str = "",
    prices_error: str = "",
    form: UploadForm | None = None,
    bad_prices: Iterable[str] = (),
) -> Response:
    """Show the page. form and bad_prices are the prices that could not be saved."""
    settings = _load(request, SECTION, LlmSettings)
    cached_answers, cached_bytes = cache_size(request.app.state.config.db_path)
    services = [
        {
            "name": name,
            "label": service.label,
            "models": service.models,
            "model": getattr(settings, f"{name}_model"),
            "stage_models": {
                kind: settings.stage_models.get(f"{name}_{kind}", "") for kind in CHEAPER_KINDS
            },
            "has_key": bool(getattr(settings, f"{name}_key").get_secret_value()),
        }
        for name, service in SERVICES.items()
    ]
    chosen_models = {choose_model(settings, kind) for kind in (STORIES, *CHEAPER_KINDS)}
    prices = []
    for model in _priced_models(settings):
        price = find_price(model, settings.prices)
        fields = {n: _format_price(getattr(price, n, None)) for n in PRICE_LABELS}
        prices.append(
            {
                "name": model,
                "label": f"${fields['input']} / ${fields['output']}" if price else "",
                "fields": _sent_prices(form, model) if form else fields,
                "is_chosen": model in chosen_models,
                "is_of_service": model in _service_models(settings),
                "has_error": model in bad_prices,
            }
        )
    context = {
        "prices": prices,
        "prices_date": PRICES_DATE,
        "price_labels": PRICE_LABELS,
        "provider": settings.provider,
        "services": services,
        "kind_labels": KIND_LABELS,
        "cached_answers": cached_answers,
        "cached_bytes": cached_bytes,
        "notice": notice,
        "error": error,
        "prices_notice": prices_notice,
        "prices_error": prices_error,
    }
    return _page(request, user, "llm.html", context, 400 if error or prices_error else 200)


def _format_price(dollars: float | None) -> str:
    return "" if dollars is None else f"{dollars:.6f}".rstrip("0").rstrip(".").replace(".", ",")
