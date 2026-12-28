"""Pages of the game sessions: list, new game, review, progress and result."""

import secrets
import textwrap
from base64 import b64encode
from pathlib import Path
from typing import Annotated, Any
from urllib.parse import quote

from fastapi import APIRouter, Form, HTTPException, Request, Response
from fastapi.responses import FileResponse, RedirectResponse
from starlette.datastructures import FormData, UploadFile

from app.core import db, sessions
from app.core.config import Config
from app.core.sessions import Session, Status
from app.core.settings import load_settings
from app.core.users import User
from app.llm.settings import SECTION, LlmSettings, has_key
from app.llm.tones import TONES
from app.pipeline.generation import (
    is_story_unfinished,
    next_stage,
    next_stages,
    planned_stages,
    voice_again,
)
from app.pipeline.lengths import LENGTHS
from app.pipeline.photos import PhotoError, directory_lock, small_copy, store_photo
from app.pipeline.recognition import pending_zones
from app.pipeline.settings import NEW_GAME_SECTION, NewGameDefaults
from app.pipeline.state import SessionState, Zone, ZonePhotos, load_state
from app.pipeline.usage import load_usage
from app.web import forms
from app.web.auth import CurrentUser
from app.web.errors import Id
from app.web.forms import ZONE_LABELS, UploadForm
from app.web.result import describe_game
from app.web.templating import templates
from app.web.usage import describe_usage

router = APIRouter()

WORKING = (Status.UPLOADING, Status.RECOGNIZING, Status.GENERATING)
STATUS_LABELS = {
    Status.UPLOADING: "Сохраняются фото",
    Status.RECOGNIZING: "Читаются карточки",
    Status.REVIEW: "Ждёт проверки",
    Status.GENERATING: "Пишется история",
    Status.FAILED: "Остановилась с ошибкой",
    Status.DONE: "Готова",
}
VOICED_AGAIN = "Озвучивается заново"
MAX_LIST_TEXT = 70  # characters of the catastrophe in the list of games
CHANGED_ELSEWHERE = (
    "Игру уже изменили в другой вкладке. На странице ваш вариант: сохраните его ещё раз, чтобы он"
    " заменил тот, или откройте страницу заново."
)
NOT_SAVED = "{}, правки не сохранены. Откройте её из списка игр."
FormText = Annotated[str, Form()]


@router.get("/")
def session_list(request: Request, user: CurrentUser) -> Response:
    """Show the sessions the user may see."""
    with db.connect(_config(request).db_path) as conn:
        found = sessions.list_sessions(conn, user)
    is_working = any(session.status in WORKING for session in found)
    context = {"games": [_list_item(session) for session in found], "is_working": is_working}
    return _page(request, user, "sessions.html", context)


def _list_item(session: Session) -> dict[str, Any]:
    try:
        state = load_state(session)
    except ValueError:  # such a game can still be deleted in the history
        state = SessionState()
    is_voiced_again = session.status == Status.GENERATING and state.audio_file
    return {
        "session": session,
        "label": VOICED_AGAIN if is_voiced_again else STATUS_LABELS[session.status],
        "text": textwrap.shorten(state.catastrophe, MAX_LIST_TEXT, placeholder="…"),
    }


@router.get("/sessions/new")
def new_page(request: Request, user: CurrentUser) -> Response:
    """Show the form of a new game."""
    return _new_page(request, user, _new_state(request))


@router.post("/sessions", max_body_size=forms.MAX_UPLOAD_BYTES)
def create(request: Request, user: CurrentUser, form: UploadForm) -> Response:
    """Create a session, store its photos and start the recognition."""
    state = _new_state(request)
    errors = forms.read_options(state, form)
    uploads, photo_errors = forms.read_photos(form)
    errors += photo_errors
    if Zone.MAIN not in uploads:
        errors.append("Добавьте хотя бы одно фото основной команды.")
    if errors:
        return _new_page(request, user, state, form, errors)

    db_path = _config(request).db_path
    form_key = str(form.get("form_key") or secrets.token_urlsafe(16))
    with db.connect(db_path) as conn:
        session_id, is_new = sessions.create_session(conn, user, form_key, state.model_dump_json())
        session = sessions.get_session(conn, session_id, user)
    if session is None or not is_new:
        return _to_session(session_id)
    try:
        _add_photos(request, user, session_id, state, uploads)
        with db.connect(db_path) as conn:
            sessions.save_session(conn, session, Status.RECOGNIZING, state.model_dump_json())
    except BaseException as error:
        with db.connect(db_path) as conn:
            sessions.delete_session(conn, session_id)
        request.app.state.worker.wake()
        if isinstance(error, PhotoError):
            return _new_page(request, user, state, form, [str(error)])
        raise
    request.app.state.worker.wake()
    return _to_session(session_id)


@router.get("/sessions/{session_id}")
def session_page(
    request: Request, user: CurrentUser, session_id: Id, saved: bool = False
) -> Response:
    """Show the page that fits the status."""
    session = _find(request, user, session_id)
    state = load_state(session)
    if session.status == Status.REVIEW:
        return _review_page(request, user, session, state, notice="Сохранено." if saved else "")
    context: dict[str, Any] = {"session": session, "state": state}
    if session.status in (Status.FAILED, Status.DONE):
        with db.connect(_config(request).db_path) as conn:
            context["usage"] = describe_usage(load_usage(conn, session_id))
    if session.status == Status.FAILED:
        context |= {"stage": next_stage(state), "is_story_unfinished": is_story_unfinished(state)}
        # The chapters of one story must have the same length.
        lengths = {} if state.chapters else LENGTHS
        context |= {"tones": TONES, "lengths": lengths, "max_wishes": forms.MAX_WISHES}
        return _page(request, user, "failed.html", context)
    progress = request.app.state.worker.progress(session_id)
    if _is_finished(session, state):
        context |= {"chapters": describe_game(state), "zones": ZONE_LABELS}
        context |= {"recording": session.status != Status.DONE, "progress": progress}
        return _page(request, user, "result.html", context)
    context |= {"steps": _steps(session, state, progress)}
    return _page(request, user, "progress.html", context)


@router.post("/sessions/{session_id}/review", max_body_size=forms.MAX_UPLOAD_BYTES)
def review(request: Request, user: CurrentUser, session_id: Id, form: UploadForm) -> Response:
    """Save the edits, then do what the pressed button says.

    Buttons: save, confirm, recognize.<zone> for new photos, refresh.<zone> for the same photos and
    refresh.all for all photos that could not be read.
    Only recognize takes new photos; with any other button they are an error, not a silent loss.
    """
    action, _, target = str(form.get("action") or "save").partition(".")
    session = _find(request, user, session_id)
    is_open = session.status == Status.REVIEW
    if not is_open and action != "save":
        return _to_session(session_id)
    state = load_state(session)
    failed = _failed_zones(state)  # before the edits: typed cards settle an error
    errors = forms.read_review(state, form)
    if not is_open or form.get("revision") != str(session.revision):
        return _review_page(request, user, session, state, form, [_conflict(session)], 409)

    uploads, photo_errors = forms.read_photos(form)
    errors += photo_errors
    zone = Zone(target) if action in ("recognize", "refresh") and target in Zone else None
    zones = failed if (action, target) == ("refresh", "all") else [zone] if zone else []
    if zone and not (uploads.get(zone) if action == "recognize" else state.photos[zone].files):
        errors.append(f"{ZONE_LABELS[zone]}: сначала выберите фото.")
    if action != "recognize":
        errors += [
            f"{ZONE_LABELS[chosen]}: выбраны новые фото. Распознайте их или уберите."
            for chosen in uploads
        ]
    if action == "confirm":
        errors += forms.find_gaps(state)

    status = Status.REVIEW
    directory = _config(request).session_dir(session_id)
    old_files = [name for chosen in uploads for name in state.photos[chosen].files]
    if zone and action == "recognize" and not errors:
        try:
            _add_photos(request, user, session_id, state, uploads)
            status = Status.RECOGNIZING
        except PhotoError as error:
            errors.append(str(error))
    elif zones and not errors:
        for chosen in zones:
            state.photos[chosen].pending = state.photos[chosen].refresh = True
        status = Status.RECOGNIZING
    elif action == "confirm" and not errors:
        status = Status.GENERATING

    # With errors the edits are saved all the same, but nothing starts.
    saved = _save(request, session, status, state)
    if status == Status.RECOGNIZING:
        new_files = [name for chosen in uploads for name in state.photos[chosen].files]
        _delete_photos(directory, old_files if saved else new_files)
    if errors or not saved:
        session = _find(request, user, session_id)
        if session.status == Status.REVIEW or (action == "save" and not saved):
            state.photos = load_state(session).photos
            errors, error_status = (errors, 400) if saved else ([_conflict(session)], 409)
            return _review_page(request, user, session, state, form, errors, error_status)
    return _to_session(session_id, "?saved=1" if saved and status == Status.REVIEW else "")


@router.post("/sessions/{session_id}/retry")
def retry(
    request: Request,
    user: CurrentUser,
    session_id: Id,
    tone: FormText = "",
    length: FormText = "",
    wishes: FormText = "",
) -> Response:
    """Continue a failed generation from the stage that failed."""
    session = _find(request, user, session_id)
    if session.status == Status.FAILED:
        state = load_state(session)
        if is_story_unfinished(state):
            forms.read_story_options(state, tone, "" if state.chapters else length, wishes)
        state.error = ""
        _save(request, session, Status.GENERATING, state)
    return _to_session(session_id)


@router.post("/sessions/{session_id}/voice")
def record_again(request: Request, user: CurrentUser, session_id: Id) -> Response:
    """Make a new MP3 of a finished game, without the LLM. The old one stays until then."""
    session = _find(request, user, session_id)
    if session.status == Status.DONE:
        state = load_state(session)
        voice_again(state)
        _save(request, session, Status.GENERATING, state)
    return _to_session(session_id)


@router.post("/sessions/{session_id}/edit")
def edit_again(request: Request, user: CurrentUser, session_id: Id) -> Response:
    """Go back from a failed generation to the review page, as long as no dice were rolled."""
    session = _find(request, user, session_id)
    state = load_state(session)
    if session.status == Status.FAILED and state.can_return_to_review:
        state.return_to_review()
        _save(request, session, Status.REVIEW, state)
    return _to_session(session_id)


@router.post("/sessions/{session_id}/delete")
def delete(
    request: Request, user: CurrentUser, session_id: Id, from_history: FormText = ""
) -> Response:
    """Delete a session with its files, whatever its status is."""
    session = _find(request, user, session_id)
    with db.connect(_config(request).db_path) as conn:
        sessions.delete_session(conn, session.id)
    request.app.state.worker.wake()
    return RedirectResponse("/admin/sessions" if from_history else "/", status_code=303)


@router.get("/sessions/{session_id}/photos/{name}")
def photo(
    request: Request, user: CurrentUser, session_id: Id, name: str, small: bool = False
) -> Response:
    """Serve a photo, or a small copy of it, to those who may see the session."""
    session = _find(request, user, session_id)
    # Only names from the state, so the path cannot lead anywhere else.
    if not any(name in photos.files for photos in load_state(session).photos.values()):
        raise HTTPException(404)
    path = _config(request).session_dir(session_id) / name
    if not path.is_file():
        raise HTTPException(404)
    headers = {"Cache-Control": "private, max-age=604800, immutable"}
    if small:
        return Response(small_copy(path), media_type="image/jpeg", headers=headers)
    return FileResponse(path, media_type="image/jpeg", headers=headers)


@router.get("/sessions/{session_id}/{name}.mp3")
def audio(request: Request, user: CurrentUser, session_id: Id, name: str) -> Response:
    """Serve the MP3 to those who may see the session. Players ask for it in ranges."""
    state = load_state(_find(request, user, session_id))
    if f"{name}.mp3" not in (state.audio_file, state.previous_audio_file):
        raise HTTPException(404)
    return FileResponse(
        _config(request).session_dir(session_id) / f"{name}.mp3",
        media_type="audio/mpeg",
        filename=f"Бункер, игра {session_id}.mp3",
        content_disposition_type="inline",
        headers={"Cache-Control": "private, no-cache"},
    )


@router.get("/sessions/{session_id}/page.html")
def shared_page(request: Request, user: CurrentUser, session_id: Id) -> Response:
    """Download the finished game as one file with the MP3 inside, for people without access."""
    session = _find(request, user, session_id)
    state = load_state(session)
    if not _is_finished(session, state):
        raise HTTPException(404)
    path = _config(request).session_dir(session_id) / state.audio_file
    context = {
        "session": session,
        "state": state,
        "chapters": describe_game(state),
        "zones": ZONE_LABELS,
        # The texts are worth sharing even if the recording is gone.
        "audio": b64encode(path.read_bytes()).decode("ascii") if path.is_file() else "",
    }
    name = quote(f"Бункер, игра {session_id}.html")
    headers = {
        "Content-Disposition": f"attachment; filename*=utf-8''{name}",
        "Cache-Control": "private, no-cache",
    }
    return templates.TemplateResponse(request, "shared.html", context, headers=headers)


def _is_finished(session: Session, state: SessionState) -> bool:
    """With a recording the game was complete before; it stays readable while it is voiced again."""
    return session.status == Status.DONE or bool(state.audio_file)


def _add_photos(
    request: Request,
    user: User,
    session_id: Id,
    state: SessionState,
    uploads: dict[Zone, list[UploadFile]],
) -> None:
    """Store new photos and mark their zones for recognition. All or nothing: raises PhotoError."""
    directory = _config(request).session_dir(session_id)
    stored: dict[Zone, list[str]] = {}
    with directory_lock:
        _find(request, user, session_id)  # a deleted session must not get a new directory
        try:
            for zone, files in uploads.items():
                stored[zone] = []
                for file in files:
                    try:
                        stored[zone].append(store_photo(file.file, directory))
                    except PhotoError as error:
                        message = f"{ZONE_LABELS[zone]}, {file.filename}: {error}."
                        raise PhotoError(message) from None
        except BaseException:
            _delete_photos(directory, [name for names in stored.values() for name in names])
            raise
    for zone, names in stored.items():
        state.photos[zone] = ZonePhotos(files=names, pending=True)


def _delete_photos(directory: Path, names: list[str]) -> None:
    for name in names:
        (directory / name).unlink(missing_ok=True)


def _config(request: Request) -> Config:
    return request.app.state.config


def _new_state(request: Request) -> SessionState:
    with db.connect(_config(request).db_path) as conn:
        defaults = load_settings(conn, request.app.state.secret, NEW_GAME_SECTION, NewGameDefaults)
    return SessionState(length=defaults.length, settings=defaults.settings)


def _find(request: Request, user: User, session_id: Id) -> Session:
    with db.connect(_config(request).db_path) as conn:
        session = sessions.get_session(conn, session_id, user)
    if session is None:
        raise HTTPException(404, "Такой игры нет.")
    return session


def _save(request: Request, session: Session, status: Status, state: SessionState) -> bool:
    """Save and wake the worker; False when the session was changed in the meantime."""
    with db.connect(_config(request).db_path) as conn:
        saved = sessions.save_session(conn, session, status, state.model_dump_json())
    request.app.state.worker.wake()
    return saved


def _to_session(session_id: Id, query: str = "") -> Response:
    return RedirectResponse(f"/sessions/{session_id}{query}", status_code=303)


def _steps(session: Session, state: SessionState, progress: str) -> list[dict[str, str]]:
    """List the stages for the progress page; state is "done", "now" or "later".

    Several of them can be "now". progress says how far the current stage is, if it is known.
    """
    if session.status == Status.UPLOADING:
        return [{"label": "Сохраняю фото", "state": "now"}]
    if session.status == Status.RECOGNIZING:
        current: list[str] = list(pending_zones(state))
        steps = [
            (zone, f"Читаю карточки: {ZONE_LABELS[zone].lower()}", not state.photos[zone].pending)
            for zone in Zone
            if state.photos[zone].files
        ]
    else:
        current = [stage.name for stage in next_stages(state)]
        steps = [(s.name, s.label, s.name in state.completed) for s in planned_stages(state)]
    return [
        {
            "label": label,
            "state": "done" if done else "now" if key in current else "later",
            "detail": progress if key in current else "",
        }
        for key, label, done in steps
    ]


def _new_page(
    request: Request,
    user: User,
    state: SessionState,
    form: FormData | None = None,
    errors: list[str] | None = None,
) -> Response:
    with db.connect(_config(request).db_path) as conn:
        llm = load_settings(conn, request.app.state.secret, SECTION, LlmSettings)
    context = _form_context(state, form, errors)
    context |= {"form_key": secrets.token_urlsafe(16), "has_key": has_key(llm)}
    return _page(request, user, "new.html", context, 400 if errors else 200)


def _review_page(
    request: Request,
    user: User,
    session: Session,
    state: SessionState,
    form: FormData | None = None,
    errors: list[str] | None = None,
    error_status: int = 400,
    notice: str = "",
) -> Response:
    context = _form_context(state, form, errors) | {
        "session": session,
        "notice": notice,
        "repeated_names": forms.repeated_names(state),
        "failures": _describe_failures(state),
    }
    return _page(request, user, "review.html", context, error_status if errors else 200)


def _conflict(session: Session) -> str:
    """Say why edits were not saved."""
    if session.status == Status.REVIEW:
        return CHANGED_ELSEWHERE
    is_reading = session.status in (Status.UPLOADING, Status.RECOGNIZING)
    return NOT_SAVED.format("Фото этой игры сейчас читаются" if is_reading else "Игра уже запущена")


def _failed_zones(state: SessionState) -> list[Zone]:
    return [zone for zone in Zone if state.photos[zone].error and state.photos[zone].files]


def _describe_failures(state: SessionState) -> list[str]:
    """Say why photos were not read. Zones with the same reason, such as no key, share a line."""
    zones_by_reason: dict[str, list[str]] = {}
    for zone in _failed_zones(state):
        zones_by_reason.setdefault(state.photos[zone].error, []).append(ZONE_LABELS[zone])
    return [f"{', '.join(labels)}: {reason}" for reason, labels in zones_by_reason.items()]


def _form_context(
    state: SessionState, form: FormData | None, errors: list[str] | None
) -> dict[str, Any]:
    return {
        "state": state,
        "errors": errors or [],
        "tones": TONES,
        "lengths": LENGTHS,
        "zones": ZONE_LABELS,
        "setting_labels": forms.NUMBER_LABELS,
        "setting_limits": forms.number_limits(),
        "setting_values": forms.setting_values(state.settings, form),
        "limits": forms,
    }


def _page(
    request: Request, user: User, template: str, context: dict[str, Any], status_code: int = 200
) -> Response:
    return templates.TemplateResponse(
        request,
        template,
        context | {"user": user},
        status_code=status_code,
        # Going back must not bring up a form that was already sent.
        headers={"Cache-Control": "no-store"},
    )
