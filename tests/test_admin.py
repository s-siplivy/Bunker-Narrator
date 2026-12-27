"""Admin area: instructions, defaults, users, cache, history and deleting sessions."""

import re
import sys
import time
from random import Random

import pytest
from fastapi.testclient import TestClient

from app.core import db, users
from app.core.config import load_config
from app.core.sessions import Status
from app.game.settings import GameSettings
from app.llm.demo import DemoProvider
from app.llm.errors import UnavailableError
from app.llm.schemas import AssessmentInput, EventsInput
from app.pipeline import worker as worker_module
from app.pipeline.generation import AUDIO_FILE
from app.pipeline.photos import directory_lock, store_photo
from app.pipeline.worker import Worker
from app.speech.recording import record
from app.web import sessions
from tests.games import PASSWORD, files, review_form, send, start, stored, work

ADMIN = {"name": "Анна", "password": PASSWORD}
OTHER = {"name": "Боря", "password": PASSWORD}
NEW_PASSWORD = "battery staple"


@pytest.fixture
def admin(client: TestClient) -> TestClient:
    """Browser of the admin; the demo provider is chosen and the worker runs only on demand."""
    client.post("/setup", data=ADMIN | {"repeat": PASSWORD})
    client.post("/admin/llm", data={"provider": "demo"})
    client.app.state.worker = Worker(load_config(), client.app.state.secret, Random(3))
    return client


def add_user(admin: TestClient, is_admin: bool = False) -> TestClient:
    """Create the second user (id 2) and return their browser."""
    form = OTHER | {"repeat": PASSWORD} | ({"is_admin": "1"} if is_admin else {})
    assert "Пользователь добавлен" in admin.post("/admin/users", data=form).text
    browser = TestClient(admin.app)
    browser.post("/login", data=OTHER)
    return browser


def rows(table: str) -> int:
    """Number of rows in a table."""
    with db.connect(load_config().db_path) as conn:
        return conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0]


def is_gone(client: TestClient, data_dir) -> bool:
    """Whether nothing is left of session 1."""
    is_hidden = client.get("/sessions/1").status_code == 404
    return is_hidden and not rows("sessions") and not list(data_dir.glob("sessions/*"))


# --- Access


def test_only_for_admins(admin: TestClient) -> None:
    other = add_user(admin)
    stranger = TestClient(admin.app)
    for page in ("instructions", "new-game", "users", "sessions"):
        assert admin.get(f"/admin/{page}").status_code == 200
        assert other.get(f"/admin/{page}").status_code == 403
        assert stranger.get(f"/admin/{page}").url.path == "/login"
    for action in ("instructions", "new-game", "users", "users/1/password", "users/1/delete"):
        assert other.post(f"/admin/{action}", data={"events": "x"}).status_code == 403
    assert other.post("/admin/llm/clear-cache").status_code == 403
    assert rows("users") == 2


# --- Settings


def test_defaults_reach_only_the_next_session(admin: TestClient) -> None:
    review = review_form(start(admin))
    before = stored()

    page = admin.post(
        "/admin/new-game",
        data={
            "length": "detailed",
            "setting.events_per_bunker": "7",
            "setting.lives_per_bunker": "",
            "setting.characters_can_die": "no",
        },
    )
    assert "Сохранено" in page.text

    form = review_form(admin.get("/sessions/new").text)
    assert form["length"] == "detailed" and form["setting.events_per_bunker"] == "7"
    admin.post("/sessions", files=files(main=1))  # even a form without these fields
    admin.post(
        "/sessions", data={"setting.events_per_bunker": "2", "length": "brief"}, files=files(main=1)
    )
    expected = GameSettings(events_per_bunker=7, characters_can_die=False)
    second, third = stored(2)[1], stored(3)[1]
    assert (second.length, second.settings) == ("detailed", expected)
    assert (third.length, third.settings.events_per_bunker) == ("brief", 2)
    assert stored() == before
    send(admin, {"revision": review["revision"]}, "save")  # empty fields keep its own values
    assert stored()[1].settings == before[1].settings and stored()[1].length == before[1].length


@pytest.mark.parametrize(
    ("form", "message"),
    [
        ({"setting.events_per_bunker": "много"}, "«Событий на бункер»: нужно целое число от 1"),
        ({"setting.lowest_chance": "99"}, "противоречат"),
    ],
)
def test_bad_defaults_are_explained_and_not_saved(
    admin: TestClient, form: dict[str, str], message: str
) -> None:
    admin.post("/admin/new-game", data={"setting.lives_per_bunker": "9"})
    page = admin.post(
        "/admin/new-game", data=form | {"length": "brief", "setting.lives_per_bunker": ""}
    )
    assert page.status_code == 400 and message in page.text
    shown = review_form(page.text)
    assert shown["length"] == "brief" and shown["setting.lives_per_bunker"] == ""
    form = review_form(admin.get("/sessions/new").text)
    assert form["setting.events_per_bunker"] == str(GameSettings().events_per_bunker)
    assert form["length"] != "brief" and form["setting.lives_per_bunker"] == "9"


def test_instructions_reach_the_prompts_of_the_next_stage(
    admin: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    send(admin, review_form(start(admin)), "confirm")
    prompts = {}
    complete = DemoProvider.complete

    def listen(self: DemoProvider, request) -> str:
        name = type(request.data).__name__
        if name == EventsInput.__name__:  # changed while the first stage is running
            admin.post(
                "/admin/instructions",
                data={"events": "Е-события", "assessment": "О-оценка $x", "stories": "И-истории"},
            )
        prompts[name] = request.instructions
        return complete(self, request)

    monkeypatch.setattr(DemoProvider, "complete", listen)
    work(admin)
    assert "Е-события" in admin.get("/admin/instructions").text

    assert "Е-события" not in prompts["EventsInput"]
    assert "О-оценка $x" in prompts["AssessmentInput"]
    assert "О-оценка $x" in prompts["FinalAssessmentInput"]
    assert "И-истории" in prompts["ChapterInput"] and "О-оценка" not in prompts["ChapterInput"]


def test_cache_is_cleared(admin: TestClient) -> None:
    start(admin)
    assert rows("llm_cache") == 2
    assert "Сохранено ответов: 2" in admin.get("/admin/llm").text
    page = admin.post("/admin/llm/clear-cache")
    assert "Кэш очищен" in page.text and "Сохранено ответов: 0" in page.text
    assert rows("llm_cache") == 0


# --- Users


def test_new_user(admin: TestClient) -> None:
    other = add_user(admin)
    assert other.get("/").url.path == "/" and "Настройки" not in other.get("/").text
    for form, message in (
        (OTHER | {"repeat": PASSWORD}, "уже есть"),
        ({"name": " ", "password": PASSWORD, "repeat": PASSWORD}, "Введите имя"),
        ({"name": "Вера", "password": "short", "repeat": "short"}, "не короче"),
        ({"name": "Вера", "password": PASSWORD, "repeat": "typo"}, "не совпадают"),
    ):
        page = admin.post("/admin/users", data=form)
        assert page.status_code == 400 and message in page.text
    assert rows("users") == 2


def test_password_change_ends_old_logins_but_not_this_one(admin: TestClient) -> None:
    other = add_user(admin)
    phone = TestClient(admin.app)
    phone.post("/login", data=ADMIN)
    form = {"password": NEW_PASSWORD, "repeat": NEW_PASSWORD}

    for user_id in (1, 2):
        page = admin.post(f"/admin/users/{user_id}/password", data=form)
        assert "Пароль изменён" in page.text

    assert phone.get("/").url.path == other.get("/").url.path == "/login"
    assert other.post("/login", data=OTHER).status_code == 401
    assert other.post("/login", data=OTHER | {"password": NEW_PASSWORD}).url.path == "/"
    assert admin.post("/admin/users/2/password", data=form | {"repeat": "x"}).status_code == 400
    assert admin.post("/admin/users/9/password", data=form).status_code == 404


def test_deleted_user_leaves_the_sessions_to_the_admin(admin: TestClient) -> None:
    other = add_user(admin)
    other.post("/sessions", files=files(main=1))

    assert "Пользователь удалён" in admin.post("/admin/users/2/delete").text

    assert other.get("/").url.path == "/login"
    assert "Боря" not in admin.get("/admin/sessions").text
    work(admin)
    assert stored()[0] == Status.REVIEW and "Игра 1" in admin.get("/").text


def test_an_admin_always_remains(admin: TestClient) -> None:
    page = admin.post("/admin/users/1/delete")
    assert page.status_code == 400 and "Себя удалить нельзя" in page.text
    second = add_user(admin, is_admin=True)
    assert second.post("/admin/users/1/delete").status_code == 200

    # The request of the first admin was already let in when the account was deleted.
    with db.connect(load_config().db_path) as conn:
        assert not users.delete_user(conn, 2, heir_id=1)
    assert rows("users") == 1 and second.get("/admin/users").status_code == 200


# --- Deleting sessions


@pytest.mark.parametrize(
    "status",
    [Status.RECOGNIZING, Status.REVIEW, Status.GENERATING, Status.FAILED, Status.DONE],
)
def test_delete_in_every_status(
    admin: TestClient, monkeypatch: pytest.MonkeyPatch, data_dir, status: Status
) -> None:
    if status == Status.RECOGNIZING:
        admin.post("/sessions", files=files(main=1))
    else:
        form = review_form(start(admin))
        if status != Status.REVIEW:
            send(admin, form, "confirm")
        if status == Status.FAILED:
            with monkeypatch.context() as patch:
                patch.setattr(DemoProvider, "complete", lambda self, request: "not json")
                work(admin)
        if status == Status.DONE:
            work(admin)
    assert stored()[0] == status
    assert "/sessions/1/delete" in admin.get("/sessions/1").text
    page = admin.get("/admin/sessions").text
    assert "Игра 1" in page and "Анна" in page and re.search(r"\d [КМ]Б", page)

    page = admin.post("/sessions/1/delete", data={"from_history": "1"})
    assert page.url.path == "/admin/sessions" and "Игра 1" not in page.text
    work(admin)
    assert is_gone(admin, data_dir)


@pytest.mark.parametrize("moment", ["recognition", "assessment", "audio", "error"])
def test_delete_while_the_worker_is_on_it(
    admin: TestClient, monkeypatch: pytest.MonkeyPatch, data_dir, moment: str
) -> None:
    complete = DemoProvider.complete
    calls = []

    def delete() -> None:
        calls.append(moment)
        admin.post("/sessions/1/delete")
        assert list(data_dir.glob("sessions/1/*"))  # the running stage keeps its files

    def ask(self: DemoProvider, request) -> str:
        if moment == "recognition" or isinstance(request.data, AssessmentInput):
            delete()
        if moment == "error":
            raise UnavailableError
        return complete(self, request)

    def speak(items, say, path, report, own_stress) -> float:
        path.write_bytes(b"half")
        delete()
        return record(items, say, path, report, own_stress)

    if moment == "recognition":
        admin.post("/sessions", files=files(main=1))
    else:
        send(admin, review_form(start(admin)), "confirm")
    if moment == "audio":
        monkeypatch.setattr("app.pipeline.generation.record", speak)
    else:
        if moment == "error":
            monkeypatch.setattr("app.pipeline.generation.stages.invent_events", None)
            with db.connect(load_config().db_path) as conn:
                state = stored()[1]
                state.completed = ["events"]
                conn.execute("UPDATE sessions SET state = ?", (state.model_dump_json(),))
        monkeypatch.setattr(DemoProvider, "complete", ask)
    work(admin)

    assert calls == [moment] and is_gone(admin, data_dir)


@pytest.mark.parametrize("page", ["new", "review"])
def test_delete_while_photos_are_stored(
    admin: TestClient, monkeypatch: pytest.MonkeyPatch, data_dir, page: str
) -> None:
    form = review_form(start(admin)) if page == "review" else {}

    def store(upload, directory) -> str:
        admin.post("/sessions/1/delete")
        return store_photo(upload, directory)

    monkeypatch.setattr("app.web.sessions.store_photo", store)
    if page == "review":
        answer = send(admin, form, "recognize.main", main=1)
    else:
        answer = admin.post("/sessions", files=files(main=1))
    assert answer.status_code == 404
    work(admin)
    assert is_gone(admin, data_dir)


def test_deleted_before_the_photos_are_stored(
    admin: TestClient, monkeypatch: pytest.MonkeyPatch, data_dir
) -> None:
    """The upload waited while the worker removed the directory."""
    form = review_form(start(admin))
    add_photos = sessions._add_photos

    def add_late(*args) -> None:
        admin.post("/sessions/1/delete")
        work(admin)
        add_photos(*args)

    monkeypatch.setattr(sessions, "_add_photos", add_late)
    assert send(admin, form, "recognize.main", main=1).status_code == 404
    assert is_gone(admin, data_dir)


def test_worker_does_not_wait_for_an_upload(admin: TestClient, data_dir) -> None:
    start(admin)
    admin.post("/sessions", files=files(main=1))
    admin.post("/sessions/1/delete")
    with directory_lock:
        work(admin)
        assert stored(2)[0] == Status.REVIEW and rows("sessions") == 2
    work(admin)
    assert rows("sessions") == 1 and not (data_dir / "sessions" / "1").exists()


def test_delete_while_the_mp3_is_played(admin: TestClient, data_dir) -> None:
    send(admin, review_form(start(admin)), "confirm")
    work(admin)
    with (data_dir / "sessions" / "1" / AUDIO_FILE).open("rb") as playing:
        admin.post("/sessions/1/delete")
        work(admin)
        assert playing.read(100)
        assert admin.get(f"/sessions/1/{AUDIO_FILE}").status_code == 404
        assert "Игра 1" not in admin.get("/admin/sessions").text
        assert is_gone(admin, data_dir) == (sys.platform != "win32")
    work(admin)
    assert is_gone(admin, data_dir)


def test_running_worker_tries_again_while_files_are_in_use(
    admin: TestClient, monkeypatch: pytest.MonkeyPatch, data_dir
) -> None:
    start(admin)
    rmtree = worker_module.shutil.rmtree
    tries = []

    def refuse_once(directory, ignore_errors: bool) -> None:
        tries.append(directory)
        if len(tries) > 1:
            rmtree(directory, ignore_errors=ignore_errors)

    monkeypatch.setattr(worker_module.shutil, "rmtree", refuse_once)
    monkeypatch.setattr(worker_module, "FILES_IN_USE_PAUSE", 0.01)
    admin.app.state.worker.start()
    try:
        admin.post("/sessions/1/delete")
        deadline = time.monotonic() + 10
        while rows("sessions") and time.monotonic() < deadline:
            time.sleep(0.01)
    finally:
        admin.app.state.worker.stop()
    assert len(tries) == 2 and is_gone(admin, data_dir)


def test_users_delete_only_their_own_sessions(admin: TestClient, data_dir) -> None:
    other = add_user(admin)
    start(admin)
    assert other.post("/sessions/1/delete").status_code == 404
    other.post("/sessions", files=files(main=1))

    assert other.post("/sessions/2/delete").url.path == "/"
    work(admin)
    assert [path.name for path in data_dir.glob("sessions/*")] == ["1"]
    assert stored()[0] == Status.REVIEW
