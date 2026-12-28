"""A game in the browser: photos, review, generation, errors, restarts and access rights."""

import json
import re
from base64 import b64decode
from contextlib import contextmanager
from io import BytesIO
from random import Random
from threading import Event
from time import sleep
from urllib.parse import unquote

import pytest
import soundfile
from fastapi.testclient import TestClient

from app.core import db
from app.core.config import load_config
from app.core.security import hash_password
from app.core.sessions import Status, save_session
from app.llm.demo import DemoProvider
from app.llm.errors import UnavailableError
from app.llm.provider import Usage
from app.llm.schemas import (
    AssessmentInput,
    ChapterInput,
    EventsInput,
    FinalAssessmentInput,
    TeamAnswer,
)
from app.main import create_app
from app.pipeline.chapters import named_modifiers
from app.pipeline.lengths import LENGTHS
from app.pipeline.state import SessionState
from app.pipeline.usage import save_usage
from app.pipeline.worker import Worker
from app.speech.errors import SpeechError
from app.web.sessions import _add_photos
from tests.conftest import hum
from tests.games import PASSWORD, audio_path, files, review_form, send, start, stored, work


@pytest.fixture
def client(client: TestClient) -> TestClient:
    """Browser of an admin; the demo provider is chosen and the worker runs only on demand."""
    client.post("/setup", data={"name": "Анна", "password": PASSWORD, "repeat": PASSWORD})
    client.post("/admin/llm", data={"provider": "demo"})
    client.app.state.worker = Worker(load_config(), client.app.state.secret, Random(3))
    return client


# --- A whole game


@pytest.mark.parametrize("reserve", [0, 1])
def test_full_game(client: TestClient, data_dir, reserve: int) -> None:
    form = {
        "tone": "epic",
        "length": "brief",
        "wishes": "Больше собак",
        "setting.events_per_bunker": "2",
    }
    html = start(client, form, scenario=1, main=2, reserve=reserve)
    assert "Проверьте карточки" in html and "Ядерная зима" in html
    assert ("скалолазание" in html) == bool(reserve)  # only the reserve team has the actress

    assert send(client, review_form(html), "confirm").url.path == "/sessions/1"
    assert "Придумываю события" in client.get("/sessions/1").text
    work(client)

    status, state = stored()
    assert status == Status.DONE and not state.error
    assert (state.tone, state.length, state.wishes) == ("epic", "brief", "Больше собак")
    assert len(state.main_events) == 2 and bool(state.simulation.reserve) == bool(reserve)
    assert set(state.voices) == {c.id for c in state.main.characters + state.reserve.characters}

    page = client.get("/sessions/1").text
    first = state.simulation.main.events[0]
    assert f"<b>{first.chance}%</b>" in page and f"<b>{first.roll}</b>" in page
    assert first.modifiers[0].reason in page
    assert "Тишина в генераторной" in page and "Эпилог" in page
    assert ("Резервный бункер" in page) == bool(reserve)
    assert "Зам+ок" not in page
    photo = f"/sessions/1/photos/{state.photos['main'].files[0]}"
    assert photo in page
    small, whole = client.get(f"{photo}?small=1"), client.get(photo)
    for answer in (small, whole):
        assert answer.headers["content-type"] == "image/jpeg"
        assert "immutable" in answer.headers["cache-control"]
    games = client.get("/").text
    assert "Готова" in games and "Ядерная зима" in games
    # The photos and the MP3, nothing temporary.
    names = {name for zone in state.photos.values() for name in zone.files}
    assert {path.name for path in (data_dir / "sessions" / "1").iterdir()} == names | {
        state.audio_file
    }


def test_lost_game_has_an_epilogue_and_no_final(client: TestClient) -> None:
    options = {
        "setting.lives_per_bunker": "1",
        "setting.main_base_chance": "0",
        "setting.modifier_limit": "0",
        "setting.lowest_chance": "0",
        "setting.critical_success_max": "0",
    }
    send(client, review_form(start(client, options)), "confirm")
    work(client)

    status, state = stored()
    assert status == Status.DONE and state.simulation.main.lost and state.final is None
    assert list(state.chapters) == ["main"] and state.chapters["main"].epilogue
    page = client.get("/sessions/1").text
    assert "Бункер погиб вместе со всеми" in page and "До финала не дошёл" in page
    assert {line.role for line in state.chapters["main"].epilogue} == {"narrator"}


def test_writer_gets_the_strongest_reasons(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    sent = []

    def complete(self: DemoProvider, request) -> str:
        if isinstance(request.data, ChapterInput):
            sent.append(request.data)
        return original(self, request)

    original = DemoProvider.complete
    monkeypatch.setattr(DemoProvider, "complete", complete)
    options = {"length": "brief", "setting.characters_can_die": "no"}
    send(client, review_form(start(client, options)), "confirm")
    work(client)

    result = stored()[1].simulation.main.events[0]
    reasons = {r.text: r.effect for r in sent[0].events[0].reasons}
    helps, harms = named_modifiers(result, LENGTHS["brief"].named_cards)
    assert helps and harms and len(helps + harms) < len(result.modifiers)
    assert reasons == {m.reason: "helps" for m in helps} | {m.reason: "harms" for m in harms}
    assert not sent[0].characters_can_die


def test_failures_are_felt_later(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    sent = []
    complete = DemoProvider.complete
    monkeypatch.setattr(
        DemoProvider, "complete", lambda self, r: sent.append(r.data) or complete(self, r)
    )
    options = {
        "setting.main_base_chance": "0",
        "setting.modifiers_total_limit": "0",
        "setting.lives_per_bunker": "20",
        "setting.characters_can_die": "no",
        "setting.events_per_bunker": "2",
    }
    send(client, review_form(start(client, options)), "confirm")
    work(client)

    state = stored()[1]
    harm = state.simulation.main.events[0].consequence
    assert harm == state.main_events[0].consequence
    assert harm.id in {m.source_id for m in state.simulation.main.events[1].modifiers}
    chapter = next(data for data in sent if isinstance(data, ChapterInput))
    assert chapter.events[0].consequence == harm.text and chapter.events[0].time == "третий день"
    final = next(data for data in sent if isinstance(data, FinalAssessmentInput))
    assert harm.id in {card.id for card in final.consequences}
    page = client.get("/sessions/1").text
    assert f"Последствие: {harm.text}" in page and "Третий день в бункере" in page
    assert state.chapters["main"].events[1].introduction in page


@pytest.mark.parametrize(
    ("times", "reasons"),
    [
        (
            [(3, "day"), (3, "day"), (2, "year")],
            ["main_events, event 2: day 3 is not later than day 3 of main_events, event 1"],
        ),
        (
            [(0, "day"), (2, "month"), (40, "day")],
            ["event 1: the amount of time must be from 1 to 999", "final_event: day 40 is not"],
        ),
    ],
)
def test_time_has_to_go_on(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, times: list, reasons: list[str]
) -> None:
    complete = DemoProvider.complete
    corrections = []

    def wrong_once(self: DemoProvider, request) -> str:
        answer = complete(self, request)
        if not isinstance(request.data, EventsInput):
            return answer
        corrections.append(request.correction)
        if len(corrections) > 1:
            return answer
        answer = json.loads(answer)
        for event, (amount, unit) in zip(
            [*answer["main_events"], answer["final_event"]], times, strict=True
        ):
            event["time"] = {"amount": amount, "unit": unit}
        return json.dumps(answer)

    monkeypatch.setattr(DemoProvider, "complete", wrong_once)
    send(client, review_form(start(client, {"setting.events_per_bunker": "2"})), "confirm")
    work(client)
    assert stored()[0] == Status.DONE
    assert len(corrections) == 2 and all(reason in corrections[1] for reason in reasons)


def test_unknown_gender_follows_the_voice(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    sent = []
    complete = DemoProvider.complete
    monkeypatch.setattr(
        DemoProvider, "complete", lambda self, r: sent.append(r.data) or complete(self, r)
    )
    form = review_form(start(client))
    form |= {f"main.{number}.gender": "unknown" for number in range(1, 5)}
    send(client, form, "confirm")
    work(client)

    voices = stored()[1].voices
    chapter = next(data for data in sent if isinstance(data, ChapterInput))
    assert {c.id: c.gender for c in chapter.characters} == {
        name: voice.gender for name, voice in voices.items()
    }
    assert len(set(voices.values())) == 4


# --- Audio


def test_player_gets_the_mp3_in_ranges(client: TestClient) -> None:
    send(client, review_form(start(client)), "confirm")
    assert client.get("/sessions/1/.mp3").status_code == 404
    work(client)

    path = audio_path()
    assert f'<audio controls preload="metadata" src="{path}">' in client.get("/sessions/1").text
    whole = client.get(path)
    assert whole.headers["content-type"] == "audio/mpeg"
    assert whole.headers["accept-ranges"] == "bytes"
    assert soundfile.info(BytesIO(whole.content)).duration > 60
    part = client.get(path, headers={"Range": "bytes=1000-1999"})
    assert part.status_code == 206 and part.content == whole.content[1000:2000]
    assert "default-src 'self'" in part.headers["content-security-policy"]


def test_page_to_share_needs_no_server(client: TestClient, data_dir) -> None:
    form = review_form(start(client)) | {"main.1.name": "<script>alert(1)</script>"}
    send(client, form, "confirm")
    address = "/sessions/1/page.html"
    assert client.get(address).status_code == 404  # not finished
    work(client)
    with db.connect(load_config().db_path) as conn:
        save_usage(conn, 1, "events", Usage("some-model", 100, 0, 0, 20), None)

    result = client.get("/sessions/1").text
    assert f'href="{address}"' in result and "Анна" in result and "Токены" in result
    answer = client.get(address)
    disposition = answer.headers["content-disposition"]
    assert disposition.startswith("attachment") and "Бункер, игра 1.html" in unquote(disposition)
    page = answer.text
    recording = data_dir / "sessions" / "1" / stored()[1].audio_file
    [audio] = re.findall(r'<audio controls src="data:audio/mpeg;base64,([^"]+)">', page)
    assert b64decode(audio) == recording.read_bytes()
    links = re.findall(r'\b(?:src|href|action)="([^"]*)"', page)
    assert all(link.startswith(("data:", "#event-")) for link in links)
    assert not re.search(r"<(script|link|form|img)|url\(|@import|/sessions/", page)
    assert "&lt;script&gt;alert(1)" in page
    assert "Анна" not in page and "Токены" not in page
    # The game itself is the same on both pages.
    game = result[result.index('<details class="card summary">') : result.index("<h2>Фото</h2>")]
    assert game.rpartition("<section")[0].strip() in page

    client.post("/sessions/1/voice")
    assert client.get(address).text == page  # readable while it is voiced again
    recording.unlink()
    page = client.get(address).text
    assert "<audio" not in page and "Эпилог" in page


@pytest.mark.parametrize(
    ("error", "shown"),
    [(SpeechError("Нет голоса."), "Нет голоса."), (RuntimeError("secret"), "Внутренняя ошибка")],
)
def test_failed_audio_is_retried_without_the_llm(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, data_dir, error: Exception, shown: str
) -> None:
    send(client, review_form(start(client)) | {"tone": "epic"}, "confirm")
    reports = []

    def fail(items, say, path, report, own_stress) -> None:
        path.write_bytes(b"half")
        report(12, 60)
        reports.append(client.get("/sessions/1").text)
        raise error

    with monkeypatch.context() as patch:
        patch.setattr("app.pipeline.generation.record", fail)
        work(client)
    status, before = stored()
    page = client.get("/sessions/1").text
    assert "Озвучиваю историю: 12 из 60…" in reports[0]
    assert status == Status.FAILED and shown in page and "secret" not in page
    assert "Озвучивается заново" not in client.get("/").text  # there is no recording yet
    assert "Тон истории" not in page  # the story is written, so the options are useless
    assert not list((data_dir / "sessions" / "1").glob("story*"))

    monkeypatch.setattr(DemoProvider, "complete", lambda self, request: pytest.fail("LLM call"))
    client.post("/sessions/1/retry")
    work(client)
    status, after = stored()
    assert status == Status.DONE and after.audio_file and after.tone == "epic"
    assert after.chapters == before.chapters and after.simulation == before.simulation


def test_session_of_an_older_version(client: TestClient) -> None:
    send(client, review_form(start(client)), "confirm")
    work(client)
    with db.connect(load_config().db_path) as conn:
        state = json.loads(conn.execute("SELECT state FROM sessions").fetchone()[0])
        del state["audio_file"], state["length"]
        for event in [*state["main_events"], state["final_event"]]:
            del event["time"], event["consequence"]
        del state["simulation"]["main"]["consequences"]
        for result in state["simulation"]["main"]["events"]:
            del result["consequence"]
        for chapter in state["chapters"].values():
            for story in chapter["events"]:
                del story["introduction"]
        conn.execute("UPDATE sessions SET state = ?", (json.dumps(state),))

    page = client.get("/sessions/1")
    assert page.status_code == 200 and "Эпилог" in page.text and "<audio" not in page.text
    assert state["main_events"][0]["description"] in page.text  # instead of the introduction
    assert client.get("/sessions/1/story.mp3").status_code == 404
    assert "/sessions/1/page.html" in page.text
    assert "<audio" not in client.get("/sessions/1/page.html").text


# --- Errors and restarts


@pytest.mark.parametrize("stage", [AssessmentInput, FinalAssessmentInput, ChapterInput])
@pytest.mark.parametrize("error", [UnavailableError(), RuntimeError("secret detail")])
def test_retry_continues_without_new_rolls(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, stage: type, error: Exception
) -> None:
    send(client, review_form(start(client)), "confirm")
    asked = []
    complete = DemoProvider.complete

    def fail(self: DemoProvider, request) -> str:
        if isinstance(request.data, stage):
            raise error
        return complete(self, request)

    def record(self: DemoProvider, request) -> str:
        asked.append(type(request.data))
        return complete(self, request)

    monkeypatch.setattr(DemoProvider, "complete", fail)
    work(client)
    status, before = stored()
    page = client.get("/sessions/1").text
    assert status == Status.FAILED and before.error in page and "secret" not in page
    assert (before.simulation is None) == (stage is AssessmentInput)
    assert ("Вернуться к карточкам" in page) == (stage is AssessmentInput)
    assert "Длина истории" in page  # no chapter is written yet

    monkeypatch.setattr(DemoProvider, "complete", record)
    client.post("/sessions/1/retry", data={"tone": "serious", "wishes": "Мягче"})
    client.post("/sessions/1/retry")  # the second click changes nothing
    work(client)

    status, after = stored()
    assert status == Status.DONE and (after.tone, after.wishes) == ("serious", "Мягче")
    assert asked[0] is stage
    assert after.main_events == before.main_events
    if before.simulation:
        assert after.simulation == before.simulation
    if before.final:
        assert after.final == before.final


def test_length_stays_once_a_chapter_is_written(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    send(client, review_form(start(client, scenario=1, main=1, reserve=1)), "confirm")
    complete = DemoProvider.complete

    def fail(self: DemoProvider, request) -> str:
        if isinstance(request.data, ChapterInput) and request.data.chapter == "reserve":
            raise UnavailableError
        return complete(self, request)

    monkeypatch.setattr(DemoProvider, "complete", fail)
    work(client)
    page = client.get("/sessions/1").text
    assert list(stored()[1].chapters) == ["main"]
    assert "Тон истории" in page and "Длина истории" not in page
    client.post("/sessions/1/retry", data={"length": "brief", "tone": "epic"})
    assert (stored()[1].length, stored()[1].tone) == ("normal", "epic")


def test_cards_can_be_edited_until_the_dice_are_rolled(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    send(client, review_form(start(client)), "confirm")
    with monkeypatch.context() as patch:
        patch.setattr(DemoProvider, "complete", lambda self, request: "not json")
        work(client)
    page = client.post("/sessions/1/edit")
    assert "Проверьте карточки" in page.text

    send(client, review_form(page.text), "confirm")
    work(client)
    before = stored()
    assert before[0] == Status.DONE

    client.post("/sessions/1/edit")
    assert stored() == before


def test_restart_goes_on_where_the_app_stopped(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    send(client, review_form(start(client)), "confirm")

    def die(self: DemoProvider, request) -> str:
        if isinstance(request.data, ChapterInput):
            raise KeyboardInterrupt  # the process ends in the middle of a stage
        return complete(self, request)

    complete = DemoProvider.complete
    with monkeypatch.context() as patch:
        patch.setattr(DemoProvider, "complete", die)
        with pytest.raises(KeyboardInterrupt):
            work(client)
    status, before = stored()
    assert status == Status.GENERATING and before.simulation

    finished = Event()

    def save(conn, session, status: Status, state: str) -> None:
        save_session(conn, session, status, state)
        if status == Status.DONE:
            finished.set()

    monkeypatch.setattr("app.pipeline.worker.save_session", save)
    with db.connect(load_config().db_path) as conn:
        conn.execute(
            "INSERT INTO sessions (user_id, form_key, status, state) VALUES (1, 'cut', ?, '{}')",
            (Status.UPLOADING,),
        )
    with TestClient(create_app(), cookies=client.cookies) as restarted:
        assert finished.wait(10)
        assert restarted.get("/sessions/2").status_code == 404
    assert stored()[1].simulation == before.simulation


def test_stop_does_not_wait_for_the_whole_track(
    client: TestClient, data_dir, monkeypatch: pytest.MonkeyPatch
) -> None:
    send(client, review_form(start(client)), "confirm")
    speaking = Event()

    @contextmanager
    def open_slow_voice(directory):
        def say(text, voice):
            speaking.set()
            sleep(0.2)
            return hum(text, voice)

        yield say

    monkeypatch.setattr("app.pipeline.generation.open_silero", open_slow_voice)
    worker = client.app.state.worker
    worker.start()
    assert speaking.wait(20)
    worker.stop()

    assert not worker._thread.is_alive()
    status, state = stored()
    assert status == Status.GENERATING and not state.error and not state.audio_file
    with db.connect(load_config().db_path) as conn:
        assert conn.execute("SELECT attempts FROM sessions").fetchone()[0] == 0
    assert not list((data_dir / "sessions" / "1").glob("*.part"))


def test_stage_that_keeps_killing_the_app_is_given_up(client: TestClient) -> None:
    send(client, review_form(start(client)), "confirm")
    with db.connect(load_config().db_path) as conn:
        conn.execute("UPDATE sessions SET attempts = 3")
    work(client)
    assert stored()[0] == Status.FAILED

    client.post("/sessions/1/retry")
    work(client)
    assert stored()[0] == Status.DONE


def test_broken_state_does_not_stop_other_sessions(client: TestClient) -> None:
    start(client)
    client.post("/sessions", files=files(main=1))
    with db.connect(load_config().db_path) as conn:
        conn.execute("UPDATE sessions SET status = 'recognizing', state = '[]' WHERE id = 1")
    work(client)
    assert stored(2)[0] == Status.REVIEW


# --- Review


def test_edits_are_saved_and_escaped(client: TestClient) -> None:
    html = start(client, scenario=1, main=1, reserve=1)
    form = review_form(html)
    form |= {
        "main.1.name": "<script>alert(1)</script>",
        "main.1.gender": "male",
        "main.1.card.1.text": "Профессия: пожарный",
        "main.1.card.1.item": "1",
        "main.1.card.2.text": "",
        "main.new1.name": "ветеринар",
        "main.new1.card.new2.text": "Багаж: собака",
        "main.new1.card.new2.item": "1",
    }
    form = {name: value for name, value in form.items() if not name.startswith("main.2.")}
    page = send(client, form, "save")

    assert "Сохранено" in page.text
    assert "<script>alert" not in page.text and "&lt;script&gt;alert" in page.text
    people = stored()[1].main.characters
    assert [c.name for c in people[1:]] == ["повар", "учительница", "ветеринар"]
    assert people[0].gender == "male" and len(people[0].traits) == 4
    assert people[0].traits[0].kind == people[3].traits[0].kind == "item"
    everybody = people + stored()[1].reserve.characters
    ids = [c.id for c in everybody] + [t.id for c in everybody for t in c.traits]
    assert len(ids) == len(set(ids))


def test_new_photos_replace_only_their_zone(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, data_dir
) -> None:
    form = review_form(start(client, scenario=1, main=1, reserve=1))
    old = stored()[1].photos
    asked = []
    complete = DemoProvider.complete
    monkeypatch.setattr(
        DemoProvider, "complete", lambda self, r: asked.append(r.data) or complete(self, r)
    )
    # Unsaved edits in three zones, then new photos for the main team.
    form |= {
        "catastrophe": "Потоп",
        "main.1.name": "исчезнет",
        "reserve.1.name": "дирижёр",
        "main.people_count": "2",
    }
    page = send(client, form, "recognize.main", main=2)
    assert "основная команда" in page.text
    work(client)

    status, state = stored()
    assert status == Status.REVIEW
    assert [(data.team, data.photo_count, data.people_count) for data in asked] == [("main", 2, 2)]
    assert state.catastrophe == "Потоп" and state.reserve.characters[0].name == "дирижёр"
    assert [c.name for c in state.main.characters] == ["хирург", "инженер"]
    assert state.photos["reserve"] == old["reserve"] and len(state.photos["main"].files) == 2
    names = {path.name for path in (data_dir / "sessions" / "1").iterdir()}
    assert names == {name for zone in state.photos.values() for name in zone.files}


def test_recognise_again_bypasses_the_cache_and_keeps_cards_on_failure(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    form = review_form(start(client)) | {"main.1.name": "дирижёр"}
    answers = [UnavailableError(), TeamAnswer(characters=[]).model_dump_json()]
    asked = []

    def complete(self: DemoProvider, request) -> str:
        asked.append(request)
        answer = answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer

    monkeypatch.setattr(DemoProvider, "complete", complete)
    for error in ("временно недоступен", "не нашлось карточек"):
        send(client, form, "refresh.main")
        work(client)
        page = client.get("/sessions/1").text
        assert error in page and "дирижёр" in page
        form = review_form(page)
    assert len(asked) == 2
    # Saving means that the user is content with the cards.
    assert "не нашлось карточек" not in send(client, form, "save").text


def test_all_unread_photos_are_tried_again_at_once(client: TestClient) -> None:
    client.post("/admin/llm", data={"provider": "claude"})
    assert "Ключ API не задан" in client.get("/sessions/new").text
    page = start(client, main=1, scenario=1, reserve=1)
    assert "Фото не прочитались" in page and page.count("Ключ API не задан") == 1

    client.post("/admin/llm", data={"provider": "demo"})
    assert "Ключ API не задан" not in client.get("/sessions/new").text
    # Typed cards settle the error of a zone, but whoever presses this button wants the photos.
    form = review_form(page) | {"main.new1.name": "исчезнет", "wishes": "Не потеряй"}
    assert "Читаю карточки" in send(client, form, "refresh.all").text
    work(client)
    status, state = stored()
    assert status == Status.REVIEW and state.wishes == "Не потеряй"
    assert state.catastrophe and state.reserve.characters
    assert state.main.characters[0].name == "хирург"
    assert "Фото не прочитались" not in client.get("/sessions/1").text


def test_generation_needs_complete_cards(client: TestClient) -> None:
    form = review_form(start(client, main=1))  # no photo of the shelter
    form = {name: value for name, value in form.items() if not name.startswith("main.")}
    page = send(client, form | {"wishes": "Не потеряй"}, "confirm")

    assert page.status_code == 400
    assert "Опишите бункер" in page.text and "хотя бы один человек" in page.text
    assert "Не потеряй" in page.text
    assert stored()[0] == Status.REVIEW

    page = send(client, review_form(page.text), "confirm", reserve=1)
    assert "выбраны новые фото" in page.text


def test_too_many_people_or_cards_keep_the_edits(client: TestClient) -> None:
    form = review_form(start(client))
    crowd = {f"reserve.new{n}.name": f"гость {n}" for n in range(31)}
    page = send(client, form | crowd, "confirm")
    assert page.status_code == 400 and "Резервная команда: не больше 30 человек" in page.text
    assert "гость 30" in page.text and stored()[0] == Status.REVIEW

    cards = {f"main.1.card.new{n}.text": f"карта {n}" for n in range(31)}
    page = send(client, review_form(page.text) | {"main.1.name": "повар"} | cards, "confirm")
    assert page.status_code == 400 and "Основная команда, повар: не больше 30 карт" in page.text
    assert "карта 30" in page.text and stored()[0] == Status.REVIEW

    form = review_form(
        send(client, form | {"revision": review_form(page.text)["revision"]}, "save").text
    )
    send(client, form, "confirm")
    assert stored()[0] == Status.GENERATING


def test_new_photos_are_not_taken_by_the_wrong_button(client: TestClient, data_dir) -> None:
    form = review_form(start(client))
    before = stored()[1].photos
    page = send(client, form | {"main.1.name": "дирижёр"}, "refresh.main", main=1)

    assert page.status_code == 400 and "выбраны новые фото" in page.text
    status, state = stored()
    assert status == Status.REVIEW and state.photos == before
    assert state.main.characters[0].name == "дирижёр"
    assert len(list((data_dir / "sessions" / "1").iterdir())) == 3


def test_change_while_photos_are_stored_keeps_the_edits(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, data_dir
) -> None:
    form = review_form(start(client))
    other_tab = TestClient(client.app, cookies=client.cookies)

    def add_late(*args) -> None:
        monkeypatch.setattr("app.web.sessions._add_photos", _add_photos)
        send(other_tab, form | {"catastrophe": "Другая вкладка"}, "recognize.main", main=1)
        work(client)
        _add_photos(*args)

    monkeypatch.setattr("app.web.sessions._add_photos", add_late)
    page = send(client, form | {"catastrophe": "Мои правки"}, "recognize.main", main=2)

    assert page.status_code == 409
    assert "Мои правки" in page.text and "в другой вкладке" in page.text
    state = stored()[1]
    assert state.catastrophe == "Другая вкладка" and len(state.photos["main"].files) == 1
    assert f"photos/{state.photos['main'].files[0]}" in page.text
    names = {path.name for path in (data_dir / "sessions" / "1").iterdir()}
    assert names == {name for zone in state.photos.values() for name in zone.files}
    assert "Мои правки" in send(client, review_form(page.text), "save").text


def test_two_tabs_and_double_clicks(client: TestClient) -> None:
    form = review_form(start(client))
    send(client, form | {"catastrophe": "Первая вкладка"}, "save")
    page = send(client, form | {"catastrophe": "Вторая вкладка"}, "save")
    assert page.status_code == 409 and "Вторая вкладка" in page.text
    assert stored()[1].catastrophe == "Первая вкладка"

    form = review_form(page.text)
    send(client, form, "confirm")
    after_first = stored()
    assert send(client, form, "confirm").status_code == 200
    assert stored() == after_first and after_first[1].catastrophe == "Вторая вкладка"

    # The game has left the review: edits must not vanish without a word.
    page = send(client, form | {"catastrophe": "Поздняя правка"}, "save")
    assert page.status_code == 409 and "Поздняя правка" in page.text
    assert "Игра уже запущена, правки не сохранены" in page.text and 'role="alert"' in page.text
    assert stored() == after_first


def test_edits_during_recognition_are_refused(client: TestClient) -> None:
    form = review_form(start(client))
    send(client, form, "refresh.main")
    page = send(client, form, "save")
    assert page.status_code == 409 and "сейчас читаются, правки не сохранены" in page.text
    assert "Читаю карточки" in send(client, form, "refresh.main").text


def test_missing_photo_file(client: TestClient, data_dir) -> None:
    start(client)
    name = stored()[1].photos["main"].files[0]
    (data_dir / "sessions" / "1" / name).unlink()
    for query in ("", "?small=1"):
        assert client.get(f"/sessions/1/photos/{name}{query}").status_code == 404


# --- New session and uploads


def test_form_sent_twice_creates_one_session(client: TestClient) -> None:
    for _ in range(2):
        page = client.post("/sessions", data={"form_key": "same"}, files=files(main=1))
        assert page.url.path == "/sessions/1"
    with db.connect(load_config().db_path) as conn:
        assert conn.execute("SELECT count(*) FROM sessions").fetchone()[0] == 1


def test_form_can_be_sent_again_after_a_bad_photo(client: TestClient) -> None:
    form = {"form_key": "same"}
    bad = [("main.photos", ("notes.txt", b"hello", "image/jpeg"))]
    assert client.post("/sessions", data=form, files=bad).status_code == 400

    page = client.post("/sessions", data=form, files=files(main=1))
    assert page.status_code == 200 and "Читаю карточки" in page.text
    work(client)
    assert stored(2)[0] == Status.REVIEW


@pytest.mark.parametrize(
    ("form", "photos", "message"),
    [
        ({}, files(scenario=1), "фото основной команды"),
        ({"setting.events_per_bunker": "0"}, files(main=1), "Событий на бункер"),
        ({"setting.lowest_chance": "99"}, files(main=1), "противоречат"),
        ({"main.people_count": "много"}, files(main=1), "число людей"),
        ({"main.people_count": "1" * 5000}, files(main=1), "число людей"),
        ({}, [("main.photos", ("notes.txt", b"hello", "image/jpeg"))], "notes.txt"),
        ({}, files(main=31), "не больше 30"),
    ],
)
def test_bad_new_session(
    client: TestClient, data_dir, form: dict[str, str], photos: list, message: str
) -> None:
    page = client.post("/sessions", data=form | {"wishes": "Не потеряй"}, files=photos)

    assert page.status_code == 400
    assert message in page.text and "Не потеряй" in page.text
    assert "Пока нет ни одной игры" in client.get("/").text
    work(client)
    assert not list((data_dir / "sessions").glob("*"))


def test_big_uploads_and_other_pages(client: TestClient) -> None:
    too_big = {"content-length": "400000000", "content-type": "multipart/form-data; boundary=x"}
    assert client.post("/sessions", content=b"--x", headers=too_big).status_code == 413
    assert "Такой страницы нет" in client.get("/nothing").text
    for number in (2**63, "9" * 5000, "abc"):
        assert client.get(f"/sessions/{number}").status_code == 404
        assert client.post(f"/sessions/{number}/delete").status_code == 404
        assert client.post(f"/admin/users/{number}/delete").status_code == 404


def test_every_answer_has_the_security_headers(client: TestClient) -> None:
    start(client)
    with db.connect(load_config().db_path) as conn:
        conn.execute("UPDATE sessions SET state = '[]'")
    browser = TestClient(client.app, cookies=client.cookies, raise_server_exceptions=False)
    too_big = {"content-length": "2000000"}
    answers = {
        200: browser.get("/health"),
        303: TestClient(client.app).get("/", follow_redirects=False),
        404: browser.get("/static/nothing"),
        413: browser.post("/nothing", content=b"x", headers=too_big),
        500: browser.get("/sessions/1"),
    }
    for status, answer in answers.items():
        assert answer.status_code == status
        assert "frame-ancestors 'none'" in answer.headers["content-security-policy"]
        assert answer.headers["x-content-type-options"] == "nosniff"
        assert answer.headers["referrer-policy"] == "same-origin"


def test_unexpected_error_has_a_page_and_no_details(client: TestClient) -> None:
    start(client)
    with db.connect(load_config().db_path) as conn:
        conn.execute("UPDATE sessions SET state = '[\"secret\"]'")
    with pytest.raises(ValueError):  # the server gets it too, for the log
        client.get("/sessions/1")

    page = TestClient(client.app, cookies=client.cookies, raise_server_exceptions=False).get(
        "/sessions/1"
    )
    assert page.status_code == 500
    assert "Внутренняя ошибка" in page.text and "secret" not in page.text


# --- Access


def test_users_see_only_their_own_sessions(client: TestClient) -> None:
    html = start(client)
    photo = f"/sessions/1/photos/{stored()[1].photos['main'].files[0]}"
    send(client, review_form(html), "confirm")
    work(client)
    audio = audio_path()
    assert client.get(audio).status_code == 200
    with db.connect(load_config().db_path) as conn:
        conn.execute(
            "INSERT INTO users (name, password_hash, is_admin, login_key)"
            " VALUES ('Боря', ?, 0, 'k')",
            (hash_password(PASSWORD),),
        )
    other = TestClient(client.app)
    assert other.get(photo).url.path == other.get(audio).url.path == "/login"
    assert other.post("/sessions", files=files(main=1)).url.path == "/login"
    other.post("/login", data={"name": "Боря", "password": PASSWORD})

    before = stored()
    assert "Игра 1" not in other.get("/").text
    for path in ("/sessions/1", photo, f"{photo}?small=1", audio, "/sessions/1/page.html"):
        assert other.get(path).status_code == 404
    for path in ("review", "retry", "edit"):
        assert other.post(f"/sessions/1/{path}", data={"action": "save"}).status_code == 404
    assert stored() == before

    assert other.post("/sessions", files=files(main=1)).url.path == "/sessions/2"
    page = client.get("/").text
    assert "Игра 2" in page and "Боря" in page
    assert client.get("/sessions/2").status_code == 200
    assert client.get("/sessions/1/photos/..%2F..%2Fbunker.db").status_code == 404


def test_state_is_plain_json(client: TestClient) -> None:
    """Defaults must not be shared between sessions."""
    state = SessionState()
    state.main.characters.append(None)
    state.photos["main"].files.append("x")
    assert SessionState().main.characters == [] and not SessionState().photos["main"].files
    assert json.loads(SessionState().model_dump_json())["photos"]["main"]["files"] == []
