"""Word stress: marks in the text, the built-in words and the list of the admin."""

from random import Random

import pytest
from fastapi.testclient import TestClient

from app.core.config import load_config
from app.core.sessions import Status
from app.llm.demo import DemoProvider
from app.pipeline.generation import AUDIO_STAGE, next_stage, voice_again
from app.pipeline.state import SessionState
from app.pipeline.worker import Worker
from app.speech.recording import Line
from app.speech.stress import read_words
from app.speech.text import prepare
from app.web.templating import strip_stress
from tests.games import PASSWORD, files, review_form, send, start, stored, work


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
        # A plural opens a sentence, a genitive does not
        ("Стены дрожат. Руки тоже, у стены.", "ст+ены дрожат. р+уки тоже, у стены."),
        # A mark in the text wins, an impossible one is dropped
        ("Стал ещё +уже, стен+ы", "стал ещё +уже, стен+ы"),
        ("за+мок, все+, м+олок+о, +основной", "замок, вс+е, молоко, +основной"),
        ("кое-к+ак, мало-м+альск+и", "кое-к+ак, мало-мальски"),
    ],
)
def test_marks(text: str, spoken: str) -> None:
    assert prepare(text) == [spoken]


def test_own_words_win_over_the_built_in_ones() -> None:
    own, bad = read_words("кл+апан\n\n  Осн+овной \nстен+ы\nза\u0301мок\nпо-м+оему\n")
    assert not bad
    text = "Стены: основной клапан, инженер-клапан, замок, зам+ок, по-моему, моему."
    assert prepare(text, own) == [
        "стен+ы: осн+овной кл+апан, инженер-кл+апан, з+амок, зам+ок, по-м+оему, моему."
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
    admin.post("/sessions/1/voice")
    assert stored()[0] == Status.GENERATING
    assert admin.get("/sessions/1/story.mp3").status_code == 200
    admin.post("/sessions/1/voice")  # the second click changes nothing
    work(admin)

    assert stored() == before
    assert "бунк+ер." in " ".join(said) and "бункер." not in " ".join(said)
    assert (data_dir / "sessions" / "1" / "story.mp3").read_bytes() == b"new"


def test_new_recording_does_not_start_stages_that_an_update_added() -> None:
    state = SessionState(completed=["events", AUDIO_STAGE])
    voice_again(state)
    assert next_stage(state).name == AUDIO_STAGE


def test_old_recording_stays_when_the_new_one_fails(
    admin: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    send(admin, review_form(start(admin)), "confirm")
    work(admin)
    old = admin.get("/sessions/1/story.mp3").content
    admin.post("/sessions/1/voice")
    monkeypatch.setattr("app.pipeline.generation.record", None)
    work(admin)

    assert stored()[0] == Status.FAILED
    assert 'src="/sessions/1/story.mp3"' in admin.get("/sessions/1").text
    assert admin.get("/sessions/1/story.mp3").content == old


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
