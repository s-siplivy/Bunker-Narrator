"""The spoken track: order and the lines that code writes from the results."""

from typing import Any

import pytest

from app.game.models import (
    BunkerResult,
    Character,
    CheckResult,
    Event,
    EventResult,
    Gender,
    Modifier,
    Outcome,
    Reward,
    RewardKind,
    SimulationResult,
)
from app.game.settings import GameSettings
from app.llm.schemas import ChapterAnswer, EventStory, StoryLine
from app.pipeline.lengths import LENGTHS
from app.pipeline.state import SessionState
from app.pipeline.track import build_track
from app.speech.effects import Effect
from app.speech.recording import Line, Pause
from app.speech.text import prepare
from app.speech.voices import NARRATOR_VOICE, SYSTEM_VOICE, Voice

DOCTOR = Voice(speaker="baya", gender="female")


def check(outcome: Outcome = Outcome.SUCCESS, **values: Any) -> CheckResult:
    """A roll with a base chance of 60 and no cards."""
    defaults = {"base_chance": 60, "modifiers": [], "modifiers_total": 0, "chance": 60, "roll": 42}
    return CheckResult(**defaults | values, outcome=outcome)


def event(outcome: Outcome = Outcome.SUCCESS, lives: int = 3, **values: Any) -> EventResult:
    extra = {key: values.pop(key) for key in ("died", "reward", "reward_holder") if key in values}
    return EventResult(
        **dict(check(outcome, **values)), event_id="", participants=[], lives_left=lives, **extra
    )


def bunker(*events: EventResult, lost: bool = False) -> BunkerResult:
    return BunkerResult(
        events=list(events), lives_left=events[-1].lives_left, lost=lost, survivors=[], inventory=[]
    )


def game(
    main: BunkerResult,
    reserve: BunkerResult | None = None,
    final: CheckResult | None = None,
    **values: Any,
) -> SessionState:
    """A finished game: every event has a line of the narrator and one of the doctor."""
    state = SessionState(**values)
    state.main.characters = [Character(id="m1", name="врач", gender=Gender.FEMALE)]
    state.voices = {"m1": DOCTOR}
    state.simulation = SimulationResult(main=main, reserve=reserve)
    state.reserve_shelter = "Старый подвал."
    state.final, state.final_event = final, Event(id="final", title="Перевал", description="Идти.")
    chapters = {"main": main.events, "reserve": reserve.events if reserve else []}
    for key, results in chapters.items():
        events = []
        for number, result in enumerate(results, 1):
            result.event_id = f"{key}{number}"
            events.append(Event(id=result.event_id, title=f"Беда {number}", description="Ой."))
        setattr(state, f"{key}_events", events)
    written = {**chapters, "final": [final]} if final else chapters
    last = [key for key, results in written.items() if results][-1]
    for key, results in written.items():
        ids = ["final"] if key == "final" else [result.event_id for result in results]
        state.chapters[key] = ChapterAnswer(
            events=[
                EventStory(
                    event_id=event_id,
                    lines=[
                        StoryLine(role="narrator", text="Было."),
                        StoryLine(role="m1", text="Я"),
                    ],
                )
                for event_id in ids
            ],
            epilogue=[StoryLine(role="narrator", text="Конец.")] if key == last else [],
            summary="-",
        )
    return state


def heard(state: SessionState) -> list[str]:
    """The track without pauses; the voice comes first, the effects have a star."""
    who = {NARRATOR_VOICE: "narrator", SYSTEM_VOICE: "system", DOCTOR: "doctor"}
    return [
        f"*{item}" if isinstance(item, Effect) else f"{who[item.voice]}: {item.text}"
        for item in build_track(state)
        if not isinstance(item, Pause)
    ]


def spoken(state: SessionState) -> str:
    return "\n".join(heard(state))


def test_whole_game_in_order() -> None:
    state = game(bunker(event(), event(roll=1)), bunker(event()), check())
    turn = ["system: Успех.", "*success", "narrator: Было.", "doctor: Я"]
    chance = "system: Шанс успеха: шестьдесят процентов. Нужно выбросить от одного до шестидесяти."

    assert heard(state)[1:] == [
        "*transition",
        "system: Основной бункер.",
        "system: Событие первое. Беда 1.",
        "narrator: Ой.",
        chance,
        "*dice",
        "system: Выпало сорок два.",
        *turn,
        "*transition",
        "system: Событие второе. Беда 2.",
        "narrator: Ой.",
        chance,
        "*dice",
        "system: Выпала единица.",
        *turn,
        "system: Основной бункер выстоял.",
        "*transition",
        "system: Резервный бункер.",
        "narrator: Старый подвал.",
        "system: Событие первое. Беда 1.",
        "narrator: Ой.",
        chance,
        "*dice",
        "system: Выпало сорок два.",
        *turn,
        "system: Резервный бункер выстоял.",
        "*transition",
        "system: Финал. Перевал.",
        "narrator: Идти.",
        chance,
        "*dice",
        "system: Выпало сорок два.",
        *turn,
        "*transition",
        "system: Эпилог.",
        "narrator: Конец.",
    ]


def test_lost_game_without_a_reserve() -> None:
    lines = heard(game(bunker(event(Outcome.FAILURE, lives=0), lost=True)))
    assert lines[-6:] == [
        "system: Бункер теряет последнюю жизнь.",
        "system: Основной бункер погиб вместе со всеми, кто в нём был.",
        "system: Игра проиграна.",
        "*transition",
        "system: Эпилог.",
        "narrator: Конец.",
    ]
    assert not any("Резервный" in line or "Финал" in line for line in lines)

    immortal = GameSettings(characters_can_die=False)
    text = spoken(game(bunker(event(Outcome.FAILURE, lives=0), lost=True), settings=immortal))
    assert "Основной бункер потерян, а с ним и вся группа." in text and "погиб" not in text


@pytest.mark.parametrize(
    ("result", "expected"),
    [
        (event(Outcome.FAILURE, lives=2), "Бункер теряет жизнь. Осталось две жизни."),
        (event(Outcome.FAILURE, lives=1), "Бункер теряет жизнь. Осталась одна жизнь."),
        (event(Outcome.CRITICAL_FAILURE, lives=5, died="m1"), "пять жизней. Погибает врач."),
        (
            event(
                Outcome.CRITICAL_SUCCESS,
                reward=Reward(id="r", kind=RewardKind.SKILL, text="меткость"),
                reward_holder="m1",
            ),
            "Новое умение: меткость. Его получает врач.",
        ),
        (
            event(
                Outcome.CRITICAL_SUCCESS, reward=Reward(id="r", kind=RewardKind.ITEM, text="насос")
            ),
            "Бункер получает: насос.",
        ),
    ],
)
def test_changes(result: EventResult, expected: str) -> None:
    text = spoken(game(bunker(result)))
    assert expected in text
    assert f"*{result.outcome}" in text


def test_success_changes_nothing_and_the_last_death_ends_the_bunker() -> None:
    assert "жизн" not in spoken(game(bunker(event())))
    lost = bunker(event(Outcome.CRITICAL_FAILURE, lives=2, died="m1"), lost=True)
    assert "Живых не осталось. Основной бункер погиб." in spoken(game(lost))


@pytest.mark.parametrize(
    ("values", "expected"),
    [
        ({"chance": 0}, "ноль процентов. Успех невозможен."),
        ({"chance": 1}, "один процент. Нужно выбросить единицу."),
        ({"chance": 100}, "сто процентов. Успех обеспечен."),
        (
            {"base_chance": 80, "modifiers_total": 35, "chance": 95},
            "Все карты вместе: плюс тридцать пять. Выше шанс быть не может."
            " Нужно выбросить от одного до девяноста пяти.",
        ),
        ({"base_chance": 20, "modifiers_total": -35, "chance": 5}, "Ниже шанс быть не может."),
    ],
)
def test_chance(values: dict[str, int], expected: str) -> None:
    assert expected in spoken(game(bunker(event(**values))))


@pytest.mark.parametrize("length", LENGTHS)
def test_main_reasons(length: str) -> None:
    modifiers = [
        Modifier(source_id=str(value), value=value, reason=f"карта {abs(value)}.")
        for value in (2, -8, 15, 6)
    ]
    result = event(modifiers=modifiers, modifiers_total=15, chance=75)
    text = spoken(game(bunker(result), length=length))
    reasons = ["Карта 15: плюс пятнадцать.", "Карта 8: минус восемь.", "Карта 6: плюс шесть."]
    assert " ".join(reasons[: LENGTHS[length].reasons]) + " Нужно" in text


def test_capped_cards_are_explained() -> None:
    modifiers = [Modifier(source_id=str(i), value=-20, reason="Карта") for i in range(2)]
    text = spoken(game(bunker(event(modifiers=modifiers, modifiers_total=-35, chance=25))))
    assert "Карта: минус двадцать. Все карты вместе: минус тридцать пять. Нужно" in text


@pytest.mark.parametrize(
    ("settings", "expected"),
    [
        ({}, "От одного до пяти: критический успех. От девяноста шести до ста: критический"),
        ({"critical_success_max": 1, "critical_failure_min": 100}, "Единица: крит"),
        ({"critical_success_max": 0, "critical_failure_min": 100}, "ста. Сто: критический провал."),
        ({"critical_success_max": 0, "critical_failure_min": 101}, "от одного до ста."),
    ],
)
def test_critical_ranges(settings: dict[str, int], expected: str) -> None:
    rules = heard(game(bunker(event()), settings=GameSettings(**settings)))[0]
    assert expected in rules
    assert ("критический" in rules) == ("крит" in expected)


def test_every_system_line_can_be_read() -> None:
    state = game(bunker(event(), event(Outcome.CRITICAL_FAILURE, lives=2)), bunker(event()))
    for item in build_track(state):
        if isinstance(item, Line):
            assert prepare(item.text), item.text
