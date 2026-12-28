"""Tokens and prices: what the providers report, how it is stored, shown and kept low by caches."""

import json
import re
from collections.abc import Callable
from random import Random
from typing import Any

import httpx2
import pytest
from fastapi.testclient import TestClient

from app.core import db
from app.core.config import load_config
from app.core.sessions import Status
from app.core.settings import load_settings
from app.llm import errors
from app.llm.demo import DemoProvider
from app.llm.prices import KNOWN_PRICES, Price, find_price
from app.llm.provider import Request, Usage, ask
from app.llm.schemas import ChapterInput, PingAnswer, PingInput
from app.llm.settings import SECTION, SERVICES, LlmSettings, create_provider
from app.pipeline import worker as worker_module
from app.pipeline.usage import Call, load_usage, save_usage
from app.pipeline.worker import Worker
from app.web.usage import format_tokens, sum_up
from tests.games import PASSWORD, review_form, send, start, stored, work

PONG = '{"ok": true}'
PING = Request("Rules.", PingInput(), PingAnswer, photos=(b"jpeg",))
OPUS = "claude-opus-5-6"


def claude(text: str = PONG, stop: str = "end_turn", **usage: Any) -> dict[str, Any]:
    """A Messages API response."""
    return {
        "type": "message",
        "role": "assistant",
        "model": OPUS,
        "content": [{"type": "text", "text": text}] if text else [],
        "stop_reason": stop,
        "usage": {"input_tokens": 100, "output_tokens": 20} | usage,
    }


def openai(text: str = PONG, stop: str = "stop", **usage: Any) -> dict[str, Any]:
    """A Chat Completions response."""
    counts = {"prompt_tokens": 100, "completion_tokens": 20, "total_tokens": 120}
    message = {"role": "assistant", "content": text}
    return {
        "object": "chat.completion",
        "model": "any-2026-12-01",
        "choices": [{"index": 0, "finish_reason": stop, "message": message}],
        "usage": counts | usage,
    }


def talk(
    name: str, *answers: Any, request: Request = PING, **settings: str
) -> tuple[list[dict[str, Any]], list[Usage], Exception | None]:
    """Ask a real provider over fake HTTP. Returns the bodies sent, the usages and the error."""
    bodies, usages, left = [], [], list(answers)

    def handler(sent: httpx2.Request) -> httpx2.Response:
        bodies.append(json.loads(sent.content))
        answer = left.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return httpx2.Response(200, json=answer)

    chosen = LlmSettings.model_validate({"provider": name, f"{name}_key": "key"} | settings)
    provider = create_provider(
        chosen, transport=httpx2.MockTransport(handler), report=usages.append
    )
    try:
        ask(provider, request)
    except errors.LlmError as error:
        return bodies, usages, error
    return bodies, usages, None


# --- What the providers report


def test_claude_usage() -> None:
    answer = claude(cache_read_input_tokens=1000, cache_creation_input_tokens=500)
    assert talk("claude", answer)[1] == [Usage(OPUS, 100, 1000, 500, 20)]


def test_openai_and_gemini_usage() -> None:
    details = {"cached_tokens": 60, "cache_write_tokens": 30}
    answer = openai(prompt_tokens_details=details)
    assert talk("openai", answer)[1] == [Usage("gpt-6.3-astra", 10, 60, 30, 20)]
    # Thinking that is only in the total is paid for as well.
    answer = openai(total_tokens=450)
    assert talk("gemini", answer)[1] == [Usage("gemini-helium", 100, 0, 0, 350)]


@pytest.mark.parametrize(
    ("name", "answers", "expected"),
    [
        ("claude", [claude("{}"), claude()], None),
        ("openai", [openai("{}"), openai()], None),
        ("gemini", [openai("no"), openai("no")], errors.InvalidAnswerError),
        ("claude", [claude(stop="max_tokens")], errors.CutOffError),
        ("openai", [openai(stop="length")], errors.CutOffError),
        ("openai", [openai(stop="content_filter")], errors.RefusedError),
    ],
)
def test_every_answer_is_counted(name: str, answers: list, expected: type | None) -> None:
    _, usages, error = talk(name, *answers)
    assert len(usages) == len(answers) and {u.output for u in usages} == {20}
    assert error is None if expected is None else isinstance(error, expected)


@pytest.mark.parametrize("name", ["claude", "openai", "gemini"])
def test_without_usage_nothing_is_counted(name: str) -> None:
    answer = (claude if name == "claude" else openai)()
    del answer["usage"]
    assert talk(name, answer)[1:] == ([], None)
    _, usages, error = talk(name, httpx2.ReadTimeout("slow"))
    assert usages == [] and isinstance(error, errors.TooSlowError)


def attempt(kind: str, model: str, output: int) -> dict[str, Any]:
    """An entry of usage.iterations."""
    cache = {"cache_read_input_tokens": 0, "cache_creation_input_tokens": 0}
    return {"type": kind, "model": model, "input_tokens": 100, "output_tokens": output} | cache


@pytest.mark.parametrize(
    ("category", "output", "is_billed"),
    [("cyber", 0, False), (None, 0, False), ("bio", 0, True), ("cyber", 7, True)],
)
def test_refusals_of_claude(category: str | None, output: int, is_billed: bool) -> None:
    refusal = claude("", "refusal", output_tokens=output)
    refusal["stop_details"] = {"type": "refusal", "category": category}
    _, usages, error = talk("claude", refusal)
    assert isinstance(error, errors.RefusedError) and len(usages) == is_billed

    # Another model takes over: its own tokens at its own price.
    first = attempt("message", "claude-opus-5-6-20261101", output)
    second = attempt("fallback_message", "claude-opus-5", 30)
    answer = claude(iterations=[first, second])
    trigger = {"type": "refusal", "category": category}
    hop = {"from": {"model": OPUS}, "to": {"model": "claude-opus-5"}, "trigger": trigger}
    answer["content"].insert(0, {"type": "fallback"} | hop)
    _, usages, error = talk("claude", answer)
    assert error is None
    expected = [Usage(OPUS, 100, 0, 0, output)] if is_billed else []
    assert usages == [*expected, Usage("claude-opus-5", 100, 0, 0, 30)]


def test_fallback_model_that_answers_at_once() -> None:
    answer = claude(iterations=[attempt("fallback_message", "claude-opus-5", 30)])
    assert [u.model for u in talk("claude", answer)[1]] == ["claude-opus-5"]


# --- Caches of the providers


def test_claude_caches_only_instructions_that_repeat() -> None:
    body = talk("claude", claude())[0][0]
    assert body["system"] == "Rules." and "cache_control" not in json.dumps(body)

    repeated = Request("Rules.", PingInput(), PingAnswer, repeats_instructions=True)
    first, second = talk("claude", claude("{}"), claude(), request=repeated)[0]
    cached = {"type": "text", "text": "Rules.", "cache_control": {"type": "ephemeral"}}
    assert first["system"] == second["system"] == [cached]
    assert "cache_control" not in json.dumps(first["messages"])


def test_openai_pays_for_a_cache_write_only_when_instructions_repeat() -> None:
    body = talk("openai", openai())[0][0]
    assert body["prompt_cache_options"] == {"mode": "explicit"}
    assert "prompt_cache_breakpoint" not in json.dumps(body)

    repeated = Request("Rules.", PingInput(), PingAnswer, repeats_instructions=True)
    body = talk("openai", openai(), request=repeated)[0][0]
    end = {"mode": "explicit"}
    assert body["messages"][0]["content"] == [
        {"type": "text", "text": "Rules.", "prompt_cache_breakpoint": end}
    ]
    # Models that would not understand it.
    for name, model in (
        ("openai", "gpt-5.5"),
        ("openai", "gpt-4o"),
        ("openai", "other"),
        ("gemini", "gemini-helium"),
    ):
        body = talk(name, openai(), request=repeated, **{f"{name}_model": model})[0][0]
        assert "prompt_cache" not in json.dumps(body)


@pytest.mark.parametrize("name", ["claude", "openai", "gemini"])
def test_correction_leaves_the_beginning_as_it_was(name: str) -> None:
    answer = claude if name == "claude" else openai
    first, second = talk(name, answer("{}"), answer())[0]
    before, after = (body["messages"][-1].pop("content") for body in (first, second))
    assert first == second
    assert after[:-1] == before and "was rejected" in after[-1]["text"]


# --- Prices


def test_cost() -> None:
    usage = Usage(OPUS, 1_000_000, 1_000_000, 1_000_000, 1_000_000)
    assert KNOWN_PRICES[OPUS].cost(usage) == pytest.approx(4 + 0.2 + 5 + 20)
    # An unknown price of the cache is no reason to call it free.
    assert Price(input=2, output=3).cost(usage) == pytest.approx(2 * 3 + 3)
    own = {OPUS: Price(input=1, output=1)}
    assert find_price(OPUS, own) == own[OPUS] and find_price(OPUS, {}) == KNOWN_PRICES[OPUS]
    assert find_price("unknown", own) is None


def test_every_suggested_model_has_a_price() -> None:
    assert {model for s in SERVICES.values() for model in s.models} <= KNOWN_PRICES.keys()


def test_sum_never_hides_an_unknown_price() -> None:
    def call(model: str, output: int) -> Call:
        return Call(1, "events", Usage(model, 0, 0, 0, output), KNOWN_PRICES.get(model))

    assert sum_up([call(OPUS, 48_000)]) == "48\xa0тыс., примерно $0,96"
    assert sum_up([call(OPUS, 100)]) == "100, меньше $0,01"
    assert sum_up([call("new", 1500)]) == "1,5\xa0тыс., цена не задана (new)"
    both = sum_up([call(OPUS, 48_000), call("new", 2000)])
    assert both == "50\xa0тыс., примерно $0,96 без учёта new: цена не задана"
    assert [format_tokens(n) for n in (999, 9_960, 999_600, 12_300_000)] == [
        "999",
        "10\xa0тыс.",
        "1\xa0млн",
        "12\xa0млн",
    ]


# --- Games


@pytest.fixture
def game(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    """Browser of an admin with the real Claude provider, whose HTTP answers come from the demo."""
    client.post("/setup", data={"name": "Анна", "password": PASSWORD, "repeat": PASSWORD})
    client.post("/admin/llm", data={"provider": "claude", "claude_key": "key"})
    client.app.state.worker = Worker(load_config(), client.app.state.secret, Random(3))
    client.bodies = []
    client.break_answer = lambda request, text: text

    def create(settings: LlmSettings, kind: str, report: Callable[[Usage], None]) -> Any:
        asked: list[Request] = []

        def handler(sent: httpx2.Request) -> httpx2.Response:
            client.bodies.append(json.loads(sent.content))
            text = client.break_answer(asked[-1], DemoProvider().complete(asked[-1]))
            return httpx2.Response(200, json=claude(text, input_tokens=1000, output_tokens=500))

        transport = httpx2.MockTransport(handler)
        provider = create_provider(settings, kind, transport=transport, report=report)
        complete = provider.complete
        provider.complete = lambda request: asked.append(request) or complete(request)
        return provider

    monkeypatch.setattr(worker_module, "create_provider", create)
    return client


def calls() -> list[Call]:
    """All stored calls."""
    with db.connect(load_config().db_path) as conn:
        return load_usage(conn)


def test_bill_of_a_game(game: TestClient) -> None:
    form = review_form(start(game, scenario=1, main=1, reserve=1))
    # The same photos again: from our own cache for free, unless the user asks for a new reading.
    # Requests that are sent at the same time are answered in any order.
    zones = {f"recognition_{z}" for z in ("scenario", "main", "reserve")}
    assert len(calls()) == 3 and {c.stage for c in calls()} == zones
    send(game, form, "refresh.main")
    work(game)
    assert len(calls()) == 4
    send(game, review_form(game.get("/sessions/1").text), "confirm")
    work(game)
    assert stored()[0] == Status.DONE

    stages = [c.stage for c in calls()][4:]
    assert stages[0] == "events" and set(stages[1:3]) == {"assessment_main", "assessment_reserve"}
    assert stages[-3:] == ["story_main", "story_reserve", "story_final"]
    assert len(game.bodies) == len(calls())
    marked = [
        c.stage for c, b in zip(calls(), game.bodies, strict=True) if "cache_control" in str(b)
    ]
    assert marked == ["story_main", "story_reserve", "story_final"]

    cost = f"{len(calls()) * (1000 * 4 + 500 * 20) / 1e6:.2f}".replace(".", ",")
    page = game.get("/sessions/1").text
    assert "Токены: " in page and f"примерно ${cost}" in page
    for text in ("Распознавание фото: 6\xa0тыс.", "События: 1,5\xa0тыс.", "Истории: 4,5\xa0тыс."):
        assert text in page
    history = game.get("/admin/sessions").text
    assert history.count(f"примерно ${cost}") == 2  # of the game and of all games

    # New prices do not change an old game.
    game.post("/admin/llm/prices", data={f"{OPUS}.input": "400", f"{OPUS}.output": "2000"})
    assert game.get("/sessions/1").text == page

    game.post("/sessions/1/delete")
    work(game)
    assert calls() == []


def test_stages_use_and_report_their_own_models(game: TestClient) -> None:
    models = {"recognition": "claude-haiku-5-5", "assessment": "claude-sonnet-5-6"}
    form = {f"claude_{kind}": model for kind, model in models.items()}
    game.post("/admin/llm", data={"provider": "claude"} | form)
    send(game, review_form(start(game)), "confirm")
    work(game)
    assert stored()[0] == Status.DONE

    models["final"] = models["assessment"]
    for call in calls():
        assert call.usage.model == models.get(call.stage.split("_")[0], OPUS), call.stage
    assert {b["model"] for b in game.bodies} == {OPUS, *models.values()}
    assert "Модели: claude-haiku-5-5, " in game.get("/sessions/1").text


def test_failed_stage_and_its_retry_are_both_paid_for(game: TestClient) -> None:
    form = review_form(start(game))
    before = len(calls())
    game.break_answer = lambda request, text: (
        "{}" if isinstance(request.data, ChapterInput) else text
    )
    send(game, form, "confirm")
    work(game)
    assert stored()[0] == Status.FAILED
    assert [c.stage for c in calls()[before:]].count("story_main") == 2  # asked twice
    spent = len(calls())
    page = game.get("/sessions/1").text
    assert f"Токены: {format_tokens(spent * 1500)}, примерно $" in page

    game.break_answer = lambda request, text: text
    game.post("/sessions/1/retry")
    work(game)
    assert stored()[0] == Status.DONE
    assert [c.stage for c in calls()[spent:]] == ["story_main", "story_final"]


def test_answer_survives_when_the_usage_cannot_be_saved(
    game: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    with db.connect(load_config().db_path) as conn:
        conn.execute("ALTER TABLE llm_usage RENAME TO gone")
    assert "Ядерная зима" in start(game)


def test_only_paid_games_show_a_bill(client: TestClient) -> None:
    client.post("/setup", data={"name": "Анна", "password": PASSWORD, "repeat": PASSWORD})
    client.post("/admin/llm", data={"provider": "demo"})
    client.app.state.worker = Worker(load_config(), client.app.state.secret, Random(3))
    send(client, review_form(start(client)), "confirm")
    work(client)
    assert stored()[0] == Status.DONE and calls() == []
    assert "Токены" not in client.get("/sessions/1").text + client.get("/admin/sessions").text


# --- The page with the prices


def price_form(html: str) -> dict[str, str]:
    """The price fields as a browser would send them."""
    html = html.split('id="prices"')[1].split("</form>")[0]
    return dict(re.findall(r'<input name="([^"]+)" value="([^"]*)"', html))


def own_prices(client: TestClient) -> dict[str, Price]:
    """What the admin has set."""
    with db.connect(load_config().db_path) as conn:
        return load_settings(conn, client.app.state.secret, SECTION, LlmSettings).prices


def test_prices_can_be_changed(client: TestClient) -> None:
    client.post("/setup", data={"name": "Анна", "password": PASSWORD, "repeat": PASSWORD})
    page = client.post("/admin/llm", data={"provider": "openai", "openai_model": "gpt-new"}).text
    assert "gpt-new: цена не задана" in page and f"{OPUS}: $4 / $20" in page
    form = price_form(page)
    assert form[f"{OPUS}.cache_read"] == "0,2" and form["gpt-new.input"] == ""

    # A call without a price gets it as soon as there is one.
    start(client)
    with db.connect(load_config().db_path) as conn:
        save_usage(conn, 1, "events", Usage("gpt-new", 1_000_000, 0, 0, 0), None)
    assert "цена не задана (gpt-new)" in client.get("/admin/sessions").text

    changes = {"gpt-new.input": "1,5", "gpt-new.output": "7.5", f"{OPUS}.output": "10"}
    page = client.post("/admin/llm/prices", data=form | changes).text
    assert "Сохранено" in page and "gpt-new: $1,5 / $7,5" in page
    assert own_prices(client) == {
        "gpt-new": Price(input=1.5, output=7.5),
        OPUS: Price(input=4, output=10, cache_read=0.2, cache_write=5),
    }
    assert "примерно $1,50" in client.get("/admin/sessions").text

    # A page from before the model was chosen does not know its price; an empty field resets one.
    old = {name: value for name, value in form.items() if not name.startswith("gpt-new")}
    client.post("/admin/llm/prices", data=old | {f"{OPUS}.output": ""})
    assert list(own_prices(client)) == ["gpt-new"]


@pytest.mark.parametrize("bad", ["много", "-1", "nan", "inf", ""])
def test_bad_price_is_not_saved(client: TestClient, bad: str) -> None:
    client.post("/setup", data={"name": "Анна", "password": PASSWORD, "repeat": PASSWORD})
    form = {"claude_model": "claude-new", "provider": "claude"}
    form = price_form(client.post("/admin/llm", data=form).text)
    form |= {"claude-new.input": bad, "claude-new.output": "3"}
    page = client.post("/admin/llm/prices", data=form)
    assert page.status_code == 400 and "Проверьте цены: claude-new" in page.text
    assert price_form(page.text) == form and own_prices(client) == {}
