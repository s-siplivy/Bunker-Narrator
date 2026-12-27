"""The background worker: one thread that runs the next stage of the next session.

The database is the queue. A session with a working status is picked up again after a restart, and
nothing else has to be recovered.
"""

import logging
import shutil
import threading
from random import Random, SystemRandom

from app.core import db
from app.core.config import Config
from app.core.sessions import (
    Session,
    Status,
    delete_session,
    save_session,
    take_next,
    unfinished_uploads,
)
from app.core.settings import load_settings
from app.llm.errors import LlmError
from app.llm.provider import Provider
from app.llm.settings import SECTION, LlmSettings, create_provider
from app.pipeline.generation import Tools, next_stage
from app.pipeline.recognition import next_zone, recognize_zone
from app.pipeline.state import SessionState, load_state
from app.speech.errors import SpeechError

logger = logging.getLogger(__name__)

# A stage that takes the whole app down must not do it, and cost money, forever.
MAX_ATTEMPTS = 3
STOP_TIMEOUT = 5.0  # seconds; an LLM call can last minutes and is simply repeated later
PAUSE_AFTER_FAILURE = 30.0  # seconds

UNEXPECTED = "Внутренняя ошибка. Попробуйте ещё раз."
INTERRUPTED = "Приложение несколько раз остановилось на этом этапе. Попробуйте ещё раз."


class Worker:
    """Runs the stages of all sessions, one at a time."""

    def __init__(self, config: Config, secret: bytes, rng: Random | None = None) -> None:
        self._config = config
        self._secret = secret
        self._rng = rng or SystemRandom()
        self._wake = threading.Event()
        self._stopping = threading.Event()
        self._thread: threading.Thread | None = None
        self._progress = (0, "")  # session id and how far its stage is

    def start(self) -> None:
        """Start the thread. It begins with the sessions that an earlier run left unfinished."""
        self._stopping.clear()
        self._remove_unfinished_uploads()
        self._thread = threading.Thread(target=self._loop, name="worker", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        """Stop after the current stage, or leave the stage behind if it takes too long."""
        self._stopping.set()
        self._wake.set()
        if self._thread:
            self._thread.join(STOP_TIMEOUT)

    def wake(self) -> None:
        """Tell the worker that a session got a working status."""
        self._wake.set()

    def progress(self, session_id: int) -> str:
        """Tell in Russian how far the running stage of a session is; empty if it does not say."""
        current, text = self._progress
        return text if current == session_id else ""

    def run_pending(self) -> None:
        """Run stages until no session needs work."""
        while not self._stopping.is_set() and self._run_one():
            pass

    def _loop(self) -> None:
        while not self._stopping.is_set():
            try:
                self.run_pending()
                self._wake.wait()
                self._wake.clear()
            except Exception:  # such as a full disk; errors of a stage do not get here
                logger.exception("the worker could not save its work")
                self._stopping.wait(PAUSE_AFTER_FAILURE)

    def _remove_unfinished_uploads(self) -> None:
        with db.connect(self._config.db_path) as conn:
            for session_id in unfinished_uploads(conn):
                shutil.rmtree(self._config.session_dir(session_id), ignore_errors=True)
                delete_session(conn, session_id)

    def _run_one(self) -> bool:
        with db.connect(self._config.db_path) as conn:
            session = take_next(conn)
        if session is None:
            return False
        try:
            state = load_state(session)
        except ValueError:
            # Otherwise the worker would meet the same broken session again and again.
            logger.exception("session %s has an unreadable state", session.id)
            status, saved = Status.FAILED, session.state
        else:
            run = self._recognize if session.status == Status.RECOGNIZING else self._generate
            status, state = run(session, state)
            saved = state.model_dump_json()
        with db.connect(self._config.db_path) as conn:
            save_session(conn, session, status, saved)
        return True

    def _recognize(self, session: Session, state: SessionState) -> tuple[Status, SessionState]:
        """Recognise one zone. A failure belongs to the zone: the user can still fill it in."""
        zone = next_zone(state)
        if zone:
            try:
                _check_attempts(session)
                recognize_zone(
                    state,
                    zone,
                    self._provider(),
                    self._config.db_path,
                    self._config.session_dir(session.id),
                )
            except Exception as error:
                state = load_state(session)  # without half-made changes
                photos = state.photos[zone]
                photos.error = _explain(error, session, zone)
                photos.pending = photos.refresh = False
        return (Status.RECOGNIZING if next_zone(state) else Status.REVIEW), state

    def _generate(self, session: Session, state: SessionState) -> tuple[Status, SessionState]:
        stage = next_stage(state)
        if stage:
            try:
                _check_attempts(session)
                stage.run(state, self._tools(session))
            except Exception as error:
                state = load_state(session)  # without half-made changes
                state.error = _explain(error, session, stage.name)
                return Status.FAILED, state
            finally:
                self._progress = (0, "")
            state.completed.append(stage.name)
        return (Status.GENERATING if next_stage(state) else Status.DONE), state

    def _tools(self, session: Session) -> Tools:
        def report(text: str) -> None:
            self._progress = (session.id, text)

        return Tools(
            provider=self._provider,
            rng=self._rng,
            directory=self._config.session_dir(session.id),
            models_dir=self._config.models_dir,
            report=report,
        )

    def _provider(self) -> Provider:
        # Read again for every stage, so that a retry uses a corrected key.
        with db.connect(self._config.db_path) as conn:
            settings = load_settings(conn, self._secret, SECTION, LlmSettings)
        return create_provider(settings)


class _InterruptedError(Exception):
    """The earlier attempts at this stage never came to an end."""


def _check_attempts(session: Session) -> None:
    if session.attempts >= MAX_ATTEMPTS:
        raise _InterruptedError


def _explain(error: Exception, session: Session, stage: str) -> str:
    """Return a Russian text that is safe to show; log what it hides."""
    if isinstance(error, LlmError | SpeechError):
        return str(error)
    if isinstance(error, _InterruptedError):
        return INTERRUPTED
    logger.error("session %s failed at %s", session.id, stage, exc_info=error)
    return UNEXPECTED
