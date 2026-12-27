"""Requests to the LLM that run at the same time: zones of photos and the two assessments."""

from collections.abc import Callable
from random import Random
from threading import Barrier, Event
from threading import enumerate as all_threads

import pytest
from fastapi.testclient import TestClient

from app.core import db
from app.core.config import load_config
from app.core.sessions import Status, save_session
from app.llm.demo import DemoProvider
from app.llm.errors import RateLimitedError, UnavailableError
from app.llm.schemas import AssessmentInput, ScenarioInput, TeamInput
from app.pipeline import worker as worker_module
from app.pipeline.together import run_together
from app.pipeline.worker import INTERRUPTED, Worker
from tests.games import PASSWORD, files, review_form, send, start, stored, work

ZONES = {"scenario": 1, "main": 1, "reserve": 1}
TIMEOUT = 10  # seconds until a test fails that would otherwise hang


@pytest.fixture
def client(client: TestClient) -> TestClient:
    """Browser of an admin; the demo provider is chosen and the worker runs only on demand."""
    client.post("/setup", data={"name": "Анна", "password": PASSWORD, "repeat": PASSWORD})
    client.post("/admin/llm", data={"provider": "demo"})
    client.app.state.worker = Worker(load_config(), client.app.state.secret, Random(3))
    return client


@pytest.fixture
def asked(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """What the demo provider is asked: a zone or the bunker of an assessment, else the type."""
    names: list[str] = []
    complete = DemoProvider.complete

    def record(self: DemoProvider, request) -> str:
        names.append(name_of(request.data))
        return complete(self, request)

    monkeypatch.setattr(DemoProvider, "complete", record)
    return names


def name_of(data: object) -> str:
    match data:
        case ScenarioInput():
            return "scenario"
        case TeamInput():
            return data.team
        case AssessmentInput():
            return data.bunker
    return type(data).__name__


def before_answer(patch: pytest.MonkeyPatch, act: Callable[[str], None]) -> None:
    """Call act with the name of the request before the demo provider answers it."""
    complete = DemoProvider.complete

    def wait(self: DemoProvider, request) -> str:
        act(name_of(request.data))
        return complete(self, request)

    patch.setattr(DemoProvider, "complete", wait)


# --- The helper


def test_results_and_errors_come_together() -> None:
    barrier = Barrier(3, timeout=TIMEOUT)  # passed only if all three run at the same time

    def task(result: object) -> object:
        barrier.wait()
        if isinstance(result, Exception):
            raise result
        return result

    error = ValueError()
    tasks = {name: lambda r=r: task(r) for name, r in {"a": 1, "b": error, "c": 3}.items()}
    assert dict(run_together(tasks)) == {"a": 1, "b": error, "c": 3}


@pytest.mark.parametrize("failures", [1, 2])
def test_rate_limit_gives_a_second_chance_after_the_others(failures: int) -> None:
    order = []
    first_try = Event()

    def limited() -> str:
        order.append("limited")
        first_try.set()
        if order.count("limited") <= failures:
            raise RateLimitedError
        return "answer"

    def other() -> str:
        assert first_try.wait(TIMEOUT)
        order.append("other")
        return "other"

    results = dict(run_together({"limited": limited, "other": other}))
    assert order == ["limited", "other", "limited"] and results["other"] == "other"
    assert results["limited"] == "answer" or isinstance(results["limited"], RateLimitedError)
    assert (results["limited"] == "answer") == (failures == 1)


def test_rate_limit_of_a_single_request_is_final() -> None:
    calls = []

    def limited() -> None:
        calls.append(1)
        raise RateLimitedError

    [(_, error)] = run_together({"only": limited})
    assert isinstance(error, RateLimitedError) and len(calls) == 1


# --- Zones


def test_zones_are_read_at_the_same_time(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    barrier = Barrier(3, timeout=TIMEOUT)
    pages = []

    def act(name: str) -> None:
        if name == "main":
            pages.append(client.get("/sessions/1").text)
        barrier.wait()
        if name == "main":
            raise UnavailableError

    before_answer(monkeypatch, act)
    page = start(client, **ZONES)

    assert pages[0].count('aria-current="step"') == 3
    status, state = stored()
    assert status == Status.REVIEW and "временно недоступен" in page
    assert state.photos["main"].error and not state.main.characters
    assert state.catastrophe and state.reserve.characters
    assert not state.photos["scenario"].error and not state.photos["reserve"].error


def test_crash_keeps_the_zones_that_are_read(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, asked: list[str]
) -> None:
    client.post("/sessions", files=files(**ZONES))
    saved = Event()
    others = Barrier(2, timeout=TIMEOUT)  # both must be on their way when the process ends

    def save(*args) -> bool:
        result = save_session(*args)
        saved.set()
        return result

    def act(name: str) -> None:
        if name != "scenario":
            assert saved.wait(TIMEOUT)  # the scenario is already stored
            others.wait()
            raise KeyboardInterrupt  # the process ends

    with monkeypatch.context() as patch:
        patch.setattr(worker_module, "save_session", save)
        before_answer(patch, act)
        with pytest.raises(KeyboardInterrupt):
            work(client)
    status, state = stored()
    assert status == Status.RECOGNIZING and state.catastrophe and asked == ["scenario"]
    assert "Читаю карточки: основная команда" in client.get("/sessions/1").text

    work(client)
    assert stored()[0] == Status.REVIEW and stored()[1].main.characters
    assert sorted(asked) == ["main", "reserve", "scenario"]


def test_zone_that_keeps_killing_the_app_is_given_up_alone(
    client: TestClient, asked: list[str]
) -> None:
    client.post("/sessions", files=files(**ZONES))
    with db.connect(load_config().db_path) as conn:
        conn.execute("UPDATE sessions SET attempts = 3")
    work(client)

    status, state = stored()
    assert status == Status.REVIEW and state.photos["scenario"].error == INTERRUPTED
    assert sorted(asked) == ["main", "reserve"]
    assert state.main.characters and state.reserve.characters


def test_delete_while_zones_are_read(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, data_dir, caplog
) -> None:
    client.post("/sessions", files=files(**ZONES))
    deleted = Event()

    def act(name: str) -> None:
        if name == "main":
            client.post("/sessions/1/delete")
            deleted.set()
        assert deleted.wait(TIMEOUT)
        assert list(data_dir.glob("sessions/1/*"))  # the requests keep their files

    before_answer(monkeypatch, act)
    work(client)
    assert client.get("/sessions/1").status_code == 404
    assert not list(data_dir.glob("sessions/*")) and not caplog.records


def test_requests_on_their_way_do_not_hold_up_the_exit(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    client.post("/sessions", files=files(**ZONES))
    barrier, answer = Barrier(4, timeout=TIMEOUT), Event()

    def act(name: str) -> None:
        barrier.wait()
        answer.wait(TIMEOUT)

    before_answer(monkeypatch, act)
    monkeypatch.setattr(worker_module, "STOP_TIMEOUT", 0)
    worker = client.app.state.worker
    worker.start()
    barrier.wait()  # all three are asked
    worker.stop()
    try:
        assert stored()[0] == Status.RECOGNIZING
        requests = [t for t in all_threads() if t.name.startswith("request-")]
        assert len(requests) == 3 and all(t.daemon for t in requests)
    finally:
        answer.set()
        worker._thread.join(TIMEOUT)
    assert not worker._thread.is_alive()


# --- Assessments


def test_teams_are_assessed_at_the_same_time(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    send(client, review_form(start(client, **ZONES)), "confirm")
    barrier = Barrier(2, timeout=TIMEOUT)
    before_answer(monkeypatch, lambda name: name in ("main", "reserve") and barrier.wait())
    work(client)

    status, state = stored()
    assert status == Status.DONE and state.simulation.reserve
    assert [a.event_id for a in state.main_assessments] == [e.id for e in state.main_events]
    assert [a.event_id for a in state.reserve_assessments] == [e.id for e in state.reserve_events]


@pytest.mark.parametrize(
    ("failing", "label"),
    [
        (["main"], "Оцениваю основную команду"),
        (["reserve"], "Оцениваю резервную команду"),
        (["main", "reserve"], "Оцениваю основную команду"),
    ],
)
def test_retry_repeats_only_the_assessment_that_failed(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    asked: list[str],
    failing: list[str],
    label: str,
) -> None:
    send(client, review_form(start(client, **ZONES)), "confirm")

    def act(name: str) -> None:
        if name in failing:
            raise UnavailableError if name == failing[0] else RuntimeError("secret")

    with monkeypatch.context() as patch:
        before_answer(patch, act)
        work(client)
    status, state = stored()
    page = client.get("/sessions/1").text
    assert status == Status.FAILED and state.simulation is None
    assert f"Этап: «{label}»" in page and "временно недоступен" in page
    assert bool(state.main_assessments) == ("main" not in failing)
    assert bool(state.reserve_assessments) == ("reserve" not in failing)

    asked.clear()
    client.post("/sessions/1/retry")
    work(client)
    assert stored()[0] == Status.DONE
    assert sorted(name for name in asked if name in ZONES) == sorted(failing)
