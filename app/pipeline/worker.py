"""The background worker: one thread that runs the next stage of the next session.

Requests to the LLM that do not depend on each other run at the same time, in threads that never
touch the state. They only write token usage and the recognition cache.

The database is the queue. A session with a working status is picked up again after a restart, and
nothing else has to be recovered.
"""

import logging
import shutil
import sqlite3
import threading
from collections.abc import Iterator
from dataclasses import replace
from functools import partial
from pathlib import Path
from random import Random, SystemRandom
from typing import Any

from app.core import db
from app.core.config import Config
from app.core.sessions import (
    Session,
    Status,
    delete_unfinished_uploads,
    deleted_sessions,
    find_state,
    forget_session,
    reset_attempts,
    save_session,
    take_next,
)
from app.core.settings import load_settings
from app.llm.errors import LlmError
from app.llm.prices import find_price
from app.llm.provider import Provider, Usage
from app.llm.schemas import ScenarioAnswer, TeamAnswer
from app.llm.settings import SECTION, LlmSettings, create_provider
from app.pipeline.generation import AUDIO_STAGE, RECORDINGS, Stage, Tools, next_stage, next_stages
from app.pipeline.photos import directory_lock
from app.pipeline.recognition import finish_zone, pending_zones, read_zone, store_answer
from app.pipeline.settings import (
    INSTRUCTIONS_SECTION,
    STRESS_SECTION,
    Instructions,
    StressSettings,
)
from app.pipeline.state import SessionState, Zone, load_state
from app.pipeline.together import run_together
from app.pipeline.usage import save_usage, stage_kind
from app.speech.errors import SpeechError

logger = logging.getLogger(__name__)

# A stage that takes the whole app down must not do it, and cost money, forever.
MAX_ATTEMPTS = 3
# Seconds; an LLM call can last minutes and is simply repeated later. Together with the 3 seconds of
# uvicorn (Dockerfile) it has to fit into stop_grace_period (compose.example.yml).
STOP_TIMEOUT = 12.0
PAUSE_AFTER_FAILURE = 30.0  # seconds
FILES_IN_USE_PAUSE = 30.0  # seconds until the next try to delete them

UNEXPECTED = "Внутренняя ошибка. Попробуйте ещё раз."
INTERRUPTED = "Приложение несколько раз остановилось на этом этапе. Попробуйте ещё раз."


class Worker:
    """Runs the stages of all sessions, one session at a time."""

    def __init__(self, config: Config, secret: bytes, rng: Random | None = None) -> None:
        self._config = config
        self._secret = secret
        self._rng = rng or SystemRandom()
        self._wake = threading.Event()
        self._stopping = threading.Event()
        self._thread: threading.Thread | None = None
        self._files_in_use = False  # some files that nobody needs are still there
        self._progress = (0, "")  # session id and how far its stage is

    def start(self) -> None:
        """Start the thread. It begins with the sessions that an earlier run left unfinished."""
        self._stopping.clear()
        with db.connect(self._config.db_path) as conn:
            delete_unfinished_uploads(conn)
        self._thread = threading.Thread(target=self._loop, name="worker", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        """Stop after the current stage, or leave the stage behind if it takes too long."""
        self._stopping.set()
        self._wake.set()
        if self._thread:
            self._thread.join(STOP_TIMEOUT)
            if not self._thread.is_alive():
                # A clean stop is not a crash; MAX_ATTEMPTS is only about those.
                with db.connect(self._config.db_path) as conn:
                    reset_attempts(conn)

    def wake(self) -> None:
        """Tell the worker that a session got a working status or was deleted."""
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
                self._wake.wait(FILES_IN_USE_PAUSE if self._files_in_use else None)
                self._wake.clear()
            except _StoppedError:
                return
            except Exception:  # such as a full disk; errors of a stage do not get here
                logger.exception("the worker could not save its work")
                self._stopping.wait(PAUSE_AFTER_FAILURE)

    def _remove_deleted(self) -> None:
        """Free the files of deleted sessions.

        Only this thread does it, between two stages, so no stage loses its files while it runs.
        Windows refuses while a file is being sent to a browser, and an upload may hold the lock
        for long; then the row stays for a new try.
        """
        with db.connect(self._config.db_path) as conn:
            session_ids = deleted_sessions(conn)
        self._files_in_use = False
        for session_id in session_ids:
            directory = self._config.session_dir(session_id)
            if not directory_lock.acquire(blocking=False):
                self._files_in_use = True
                return
            try:
                shutil.rmtree(directory, ignore_errors=True)
            finally:
                directory_lock.release()
            if directory.exists():
                self._files_in_use = True
                continue
            with db.connect(self._config.db_path) as conn:
                forget_session(conn, session_id)

    def _remove_old_recordings(self) -> None:
        """Delete the recordings before the previous one, and those that a crash left behind.

        Only this thread makes recordings, so none of them is still on its way to the state.
        """
        by_directory: dict[Path, list[Path]] = {}
        for path in self._config.sessions_dir.glob(f"*/{RECORDINGS}"):
            by_directory.setdefault(path.parent, []).append(path)
        for directory, recordings in by_directory.items():
            if len(recordings) == 1:
                continue
            with db.connect(self._config.db_path) as conn:
                saved = find_state(conn, int(directory.name))
            if saved is None:
                continue  # deleted: _remove_deleted takes the whole directory
            try:
                state = SessionState.model_validate_json(saved)
            except ValueError:
                continue  # unreadable; better too many files than a lost one
            for path in recordings:
                if path.name not in (state.audio_file, state.previous_audio_file):
                    try:
                        path.unlink(missing_ok=True)
                    except OSError:  # Windows, while it is being played
                        self._files_in_use = True

    def _run_one(self) -> bool:
        self._remove_deleted()
        self._remove_old_recordings()
        with db.connect(self._config.db_path) as conn:
            session = take_next(conn)
        if session is None:
            return False
        try:
            state = load_state(session)
        except ValueError:
            # Otherwise the worker would meet the same broken session again and again.
            logger.exception("session %s has an unreadable state", session.id)
            with db.connect(self._config.db_path) as conn:
                save_session(conn, session, Status.FAILED, session.state)
            return True
        run = self._recognize if session.status == Status.RECOGNIZING else self._generate
        for status, changed in run(session, state):
            with db.connect(self._config.db_path) as conn:
                # Not saved when the session was deleted; the requests on their way still end first.
                if save_session(conn, session, status, changed.model_dump_json()):
                    session = replace(session, revision=session.revision + 1)
        return True

    def _recognize(
        self, session: Session, state: SessionState
    ) -> Iterator[tuple[Status, SessionState]]:
        """Recognise the waiting zones at the same time and yield the state after each of them.

        A failure belongs to the zone: the user can still fill it in.
        """
        zones = pending_zones(state)
        if session.attempts:  # after a crash one by one, to give up only the zone that causes it
            zones = zones[:1]
        before = state.model_copy(deep=True)  # for the threads: the state itself changes meanwhile

        def read(zone: Zone) -> ScenarioAnswer | TeamAnswer:
            _check_attempts(session)
            return read_zone(
                before,
                zone,
                self._provider(session, f"recognition_{zone}"),
                self._config.db_path,
                self._config.session_dir(session.id),
            )

        for zone, answer in run_together({zone: partial(read, zone) for zone in zones}):
            try:
                if isinstance(answer, Exception):
                    raise answer
                store_answer(state, zone, answer)
            except Exception as error:
                finish_zone(state, zone, _explain(error, session, zone))
            yield (Status.RECOGNIZING if pending_zones(state) else Status.REVIEW), state

    def _generate(
        self, session: Session, state: SessionState
    ) -> Iterator[tuple[Status, SessionState]]:
        """Run the next stage, or the next ones at the same time, and yield the state."""
        stages = next_stages(state)
        if len(stages) > 1 and not session.attempts:  # after a crash one by one, as above
            yield from self._generate_together(session, state, stages)
            return
        if stages:
            stage = stages[0]
            try:
                _check_attempts(session)
                stage.run(state, self._tools(session, stage.name))
            except _StoppedError:
                raise  # not a failure: the stage starts again after the restart
            except Exception as error:
                state = load_state(session)  # without half-made changes
                state.error = _explain(error, session, stage.name)
                if stage.name != AUDIO_STAGE or not state.audio_file:
                    yield Status.FAILED, state
                    return
                # Only a new recording failed: the game is as complete as before.
            finally:
                self._progress = (0, "")
            state.completed.append(stage.name)
        yield (Status.GENERATING if next_stage(state) else Status.DONE), state

    def _generate_together(
        self, session: Session, state: SessionState, stages: list[Stage]
    ) -> Iterator[tuple[Status, SessionState]]:
        """Run stages at the same time. What succeeds is kept, whatever happens to the others."""

        def run(stage: Stage, own: SessionState) -> Any:
            stage.run(own, self._tools(session, stage.name))
            return getattr(own, stage.result)

        tasks = {s.name: partial(run, s, state.model_copy(deep=True)) for s in stages}
        fields = {s.name: s.result for s in stages}
        errors = {}
        for name, result in run_together(tasks):
            if isinstance(result, Exception):
                errors[name] = _explain(result, session, name)
                continue
            setattr(state, fields[name], result)
            state.completed.append(name)
            yield Status.GENERATING, state
        if errors:
            # Of the stage that the page names: the first one that is not finished.
            state.error = next(errors[stage.name] for stage in stages if stage.name in errors)
            yield Status.FAILED, state

    def _tools(self, session: Session, stage: str) -> Tools:
        def report(text: str) -> None:
            # The speech engine crashes when the process exits while it runs.
            if self._stopping.is_set():
                raise _StoppedError
            self._progress = (session.id, text)

        with db.connect(self._config.db_path) as conn:
            instructions = load_settings(conn, self._secret, INSTRUCTIONS_SECTION, Instructions)
            stress = load_settings(conn, self._secret, STRESS_SECTION, StressSettings)
        return Tools(
            provider=partial(self._provider, session, stage),
            instructions=instructions,
            own_stress=stress.words,
            rng=self._rng,
            directory=self._config.session_dir(session.id),
            models_dir=self._config.models_dir,
            report=report,
        )

    def _provider(self, session: Session, stage: str) -> Provider:
        # Read again for every stage, so that a retry uses a corrected key.
        with db.connect(self._config.db_path) as conn:
            settings = load_settings(conn, self._secret, SECTION, LlmSettings)

        def report(usage: Usage) -> None:
            # At once and apart from the state: a stage that fails later has been paid for too.
            try:
                with db.connect(self._config.db_path) as conn:
                    price = find_price(usage.model, settings.prices)
                    save_usage(conn, session.id, stage, usage, price)
            except sqlite3.Error:  # not worth losing the answer
                logger.exception("session %s: the usage of a call was not saved", session.id)

        return create_provider(settings, stage_kind(stage), report=report)


class _StoppedError(Exception):
    """The app is shutting down."""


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
