"""Word stress: marks in the text, the built-in words and the list of the admin."""

import sys
from random import Random

import pytest
from fastapi.testclient import TestClient

from app.core.config import load_config
from app.core.sessions import Status
from app.llm.demo import DemoProvider
from app.pipeline.generation import AUDIO_STAGE, next_stage, voice_again
from app.pipeline.state import SessionState
from app.pipeline.worker import Worker
from app.speech.errors import SpeechError
from app.speech.recording import Line
from app.speech.stress import read_words
from app.speech.text import prepare
from app.web.templating import strip_stress
from tests.games import PASSWORD, audio_path, files, review_form, send, start, stored, work


@pytest.fixture
def admin(client: TestClient) -> TestClient:
    """Browser of the admin; the demo provider is chosen and the worker runs only on demand."""
    client.post("/setup", data={"name": "Анна", "password": PASSWORD, "repeat": PASSWORD})
    client.post("/admin/llm", data={"provider": "demo"})
    client.app.state.worker = Worker(load_config(), client.app.state.secret, Random(3))
    return client


@pytest.mark.parametrize(
    ("text", "spoken"),
    [
        # Built-in words, in any case and in every form that is listed
        ("Все молчат, мешает лень.", "вс+е молчат, мешает л+ень."),
        ("Всё в основном бункере", "всё в основн+ом бункере"),
        ("Трёхлетняя, трёхсотый, трёх", "трёх-летняя, трёх-сотый, трёх"),
        ("Переносная рация, в переносном смысле", "переносн+ая рация, в переносном смысле"),
        # A plural opens a sentence, a singular does not
        ("Стены дрожат. Руки тоже, у стены.", "ст+ены дрожат. р+уки тоже, у стены."),
        ("Стены не дрожат. Окна целы!", "ст+ены не дрожат. +окна целы!"),
        ("Берега не видно. Стены больше нет.", "берега не видно. стены больше нет."),
        ("Голоса он не слышит. Волны не б+ыло.", "голоса он не слышит. волны не б+ыло."),
        ("Стены стоят. Выхода нет.", "ст+ены стоят. выхода нет."),
        ("Стены дрожат, но никто не спит.", "ст+ены дрожат, но никто не спит."),
        ("Руки мёрзнут — перчаток нет.", "р+уки мёрзнут – перчаток нет."),
        # Written without "ё", so not "сёстры"
        ("Имя сестры, сёстры, склады", "имя сестр+ы, сёстры, скл+ады"),
        # Two eyes and one eye
        ("Глаза болят, он без глаза.", "глаз+а болят, он без глаза."),
        ("Одног+о глаза нет, левого глаза, их глаза", "одног+о глаза нет, левого глаза, их глаз+а"),
        # "Still" written without "ё"
        (
            "Все-таки все равно, но все же все ещё все равны",
            "всё-таки всё равн+о, но всё же вс+е ещё вс+е равны",
        ),
        # The neighbours decide
        ("Ему всё равно, а равно и ей.", "ему всё равн+о, а равно и ей."),
        ("Два шага, оба ряда, без шага", "два шаг+а, оба ряд+а, без шага"),
        ("В среду, к среде, про среду", "в ср+еду, к ср+еде, про среду"),
        ("Ещё уже. Лаз стал уже. Он стал уже стар.", "ещё +уже. лаз стал +уже. он стал уж+е стар."),
        # A mark in the text wins, an impossible one is dropped
        ("Стал ещё +уже, стен+ы, вс+е равно", "стал ещё +уже, стен+ы, вс+е равно"),
        ("за+мок, все+, м+олок+о, +основной", "замок, вс+е, молоко, +основной"),
        ("кое-к+ак, мало-м+альск+и", "кое-к+ак, мало-мальски"),
    ],
)
def test_marks(text: str, spoken: str) -> None:
    assert prepare(text) == [spoken]


def test_own_words_win_over_everything() -> None:
    own, bad = read_words("кл+апан\n\n  Осн+овной \nстен+ы\nза\u0301мок\nпо-м+оему\nвс+е\n")
    assert not bad
    text = (
        "Стены: основной клапан, инженер-клап+ан, замок, зам+ок, по-моему, по-мо+ему, моему,"
        " все равно, все-таки."
    )
    assert prepare(text, own) == [
        "стен+ы: осн+овной кл+апан, инженер-кл+апан, з+амок, з+амок, по-м+оему, по-м+оему, моему,"
        " вс+е равн+о, всё-таки."
    ]


def test_bad_lines_are_found() -> None:
    lines = ["замок", "за+мок", "з+ам+ок", "два сл+ова", "l+ock", "+", "-з+амок", "замок+"]
    assert read_words("\n".join([*lines, "зам+ок"])) == ({"замок": "зам+ок"}, lines)


def test_pages_show_no_marks() -> None:
    assert strip_stress("Зам+ок, за+мок, все+ и 2+2, +5") == "Замок, замок, все и 2+2, +5"


def test_corrected_word_is_heard_after_a_new_recording(
    admin: TestClient, monkeypatch: pytest.MonkeyPatch, data_dir
) -> None:
    send(admin, review_form(start(admin)), "confirm")
    work(admin)
    before = stored()
    said = []

    def record(items, say, path, report, own_stress) -> None:
        path.write_bytes(b"new")
        text = " ".join(item.text for item in items if isinstance(item, Line))
        said.extend(prepare(text, own_stress))

    monkeypatch.setattr("app.pipeline.generation.record", record)
    monkeypatch.setattr(DemoProvider, "complete", lambda self, request: pytest.fail("LLM call"))
    page = admin.post("/admin/stress", data={"words": "бунк+ер\nза+мок"})
    assert page.status_code == 400 and "«за+мок»" in page.text and "бунк+ер" in page.text
    assert "бунк+ер" not in admin.get("/admin/stress").text
    page = admin.post("/admin/stress", data={"words": "успе\u0301х\r\nбунк+ер"})
    assert "Сохранено" in page.text and "бунк+ер\nусп+ех</textarea>" in page.text

    assert "Озвучить заново" in admin.get("/sessions/1").text
    old = audio_path()
    admin.post("/sessions/1/voice")
    assert stored()[0] == Status.GENERATING
    assert "Озвучивается заново" in admin.get("/").text
    page = admin.get("/sessions/1").text
    assert "Озвучиваю заново" in page and old in page and "Эпилог" in page
    assert "Озвучить заново" not in page
    admin.post("/sessions/1/voice")  # the second click changes nothing
    work(admin)

    status, state = stored()
    names = {"audio_file": before[1].audio_file, "previous_audio_file": ""}
    assert (status, state.model_copy(update=names)) == before
    assert "бунк+ер." in " ".join(said) and "бункер." not in " ".join(said)
    # A new address, so that no browser plays the old recording from its cache. Somebody may still
    # be listening to that one, so it goes only with the next recording.
    new = audio_path()
    assert new != old and admin.get(new).content == b"new"
    work(admin)
    assert admin.get(old).status_code == 200 and old not in admin.get("/sessions/1").text
    admin.post("/sessions/1/voice")
    work(admin)
    work(admin)
    assert admin.get(old).status_code == 404 and admin.get(new).status_code == 200
    assert {f"/sessions/1/{name}" for name in recordings(data_dir)} == {new, audio_path()}


def test_new_recording_does_not_start_stages_that_an_update_added() -> None:
    state = SessionState(completed=["events", AUDIO_STAGE])
    voice_again(state)
    assert next_stage(state).name == AUDIO_STAGE


def test_new_recordings_while_the_first_one_is_played(admin: TestClient, data_dir) -> None:
    send(admin, review_form(start(admin)), "confirm")
    work(admin)
    old = audio_path()
    with (data_dir / old.lstrip("/")).open("rb") as playing:
        for _ in range(2):
            admin.post("/sessions/1/voice")
            work(admin)
        assert stored()[0] == Status.DONE and not stored()[1].error
        assert playing.read(100)
        assert len(recordings(data_dir)) == (3 if sys.platform == "win32" else 2)
    work(admin)
    state = stored()[1]
    assert set(recordings(data_dir)) == {state.audio_file, state.previous_audio_file}
    assert not old.endswith(state.previous_audio_file)


def test_game_stays_complete_when_the_new_recording_fails(
    admin: TestClient, monkeypatch: pytest.MonkeyPatch, data_dir
) -> None:
    send(admin, review_form(start(admin)), "confirm")
    work(admin)
    before, old = stored(), audio_path()
    admin.post("/sessions/1/voice")

    def fail(*args) -> None:
        raise SpeechError("Нет голоса.")

    with monkeypatch.context() as patch:
        patch.setattr("app.pipeline.generation.record", fail)
        work(admin)
    status, state = stored()
    assert status == Status.DONE and state.error == "Нет голоса."
    assert state.model_copy(update={"error": ""}) == before[1]
    page = admin.get("/sessions/1").text
    assert "Нет голоса." in page and "Озвучить заново" in page and "Эпилог" in page
    assert audio_path() == old and admin.get(old).status_code == 200
    assert recordings(data_dir) == [state.audio_file]

    admin.post("/sessions/1/voice")
    assert "Нет голоса." not in admin.get("/sessions/1").text
    work(admin)
    assert stored()[0] == Status.DONE and not stored()[1].error and audio_path() != old

    admin.post("/sessions/1/voice")
    with monkeypatch.context() as patch:
        patch.setattr("app.pipeline.generation.record", fail)
        work(admin)
    work(admin)
    assert admin.get(old).status_code == 200  # a failure does not count as the next recording


def recordings(data_dir) -> list[str]:
    return [path.name for path in (data_dir / "sessions" / "1").glob("story*")]


def test_who_may_do_what(admin: TestClient) -> None:
    admin.post("/admin/users", data={"name": "Боря", "password": PASSWORD, "repeat": PASSWORD})
    other = TestClient(admin.app)
    other.post("/login", data={"name": "Боря", "password": PASSWORD})
    assert other.get("/admin/stress").status_code == 403
    assert other.post("/admin/stress", data={"words": "кл+апан"}).status_code == 403
    admin.post("/sessions", files=files(main=1))
    assert other.post("/sessions/1/voice").status_code == 404
    admin.post("/sessions/1/voice")  # not finished yet
    assert stored()[0] == Status.RECOGNIZING
