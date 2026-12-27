"""Admin page: words that the voice has to stress in a given way."""

from typing import Annotated

from fastapi import APIRouter, Form, Request, Response
from fastapi.responses import RedirectResponse

from app.core import db
from app.core.settings import load_settings, save_settings
from app.pipeline.settings import STRESS_SECTION, StressSettings
from app.speech.stress import read_words
from app.web.auth import AdminUser
from app.web.templating import templates

router = APIRouter(prefix="/admin/stress")

MAX_LENGTH = 20_000
MAX_SHOWN = 10  # bad lines in one message


@router.get("")
def stress_page(request: Request, user: AdminUser, saved: bool = False) -> Response:
    """Show the list, one word per line."""
    with db.connect(request.app.state.config.db_path) as conn:
        settings = load_settings(conn, request.app.state.secret, STRESS_SECTION, StressSettings)
    words = "\n".join(sorted(settings.words.values(), key=lambda word: word.replace("+", "")))
    return _page(request, user, words, notice="Сохранено." if saved else "")


@router.post("")
def save_stress(request: Request, user: AdminUser, words: Annotated[str, Form()] = "") -> Response:
    """Save the list, or explain which lines are wrong and save nothing."""
    if len(words) > MAX_LENGTH:
        return _page(request, user, words, error="Не сохранено. Список слишком длинный.")
    known, bad_lines = read_words(words)
    if bad_lines:
        shown = ", ".join(f"«{line[:50]}»" for line in bad_lines[:MAX_SHOWN])
        more = f" и ещё {len(bad_lines) - MAX_SHOWN}" if len(bad_lines) > MAX_SHOWN else ""
        error = (
            "Не сохранено. В каждой строке нужно одно русское слово с одним плюсом перед ударной"
            f" гласной. Исправьте: {shown}{more}."
        )
        return _page(request, user, words, error=error)
    with db.connect(request.app.state.config.db_path) as conn:
        save_settings(
            conn, request.app.state.secret, STRESS_SECTION, StressSettings, {"words": known}
        )
    return RedirectResponse("/admin/stress?saved=1", status_code=303)


def _page(
    request: Request, user: AdminUser, words: str, notice: str = "", error: str = ""
) -> Response:
    context = {
        "user": user,
        "words": words,
        "max_length": MAX_LENGTH,
        "notice": notice,
        "error": error,
    }
    return templates.TemplateResponse(
        request, "stress.html", context, status_code=400 if error else 200
    )
