"""The spoken track: order and the lines that code writes from the results."""

from typing import Any

import pytest

from app.game.models import (
    BunkerResult,
    Character,
    CheckResult,
    Consequence,
    Event,
    EventResult,
    EventTime,
    Gender,
    Modifier,
    Outcome,
    Reward,
    RewardKind,
    SimulationResult,
    TimeUnit,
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
    extras = ("died", "reward", "reward_holder", "consequence")
    extra = {key: values.pop(key) for key in extras if key in values}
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
    """A finished game: the first event of a bunker is on day 3, then comes week 2."""
    state = SessionState(**values)
    state.main.characters = [Character(id="m1", name="врач", gender=Gender.FEMALE)]
    state.voices = {"m1": DOCTOR}
    state.simulation = SimulationResult(main=main, reserve=reserve)
    state.reserve_shelter = "Старый подвал."
    state.final, state.final_event = (
        final,
        Event(
            id="final",
            title="Перевал",
            description="Идти.",
            time=EventTime(amount=2, unit=TimeUnit.YEAR),
        ),
    )
    chapters = {"main": main.events, "reserve": reserve.events if reserve else []}
    for key, results in chapters.items():
        events = []
        for number, result in enumerate(results, 1):
            result.event_id = f"{key}{number}"
            time = (
                EventTime(amount=3, unit="day") if number == 1 else EventTime(amount=2, unit="week")
            )
            events.append(
                Event(id=result.event_id, title=f"Беда {number}", description="Ой.", time=time)
            )
        setattr(state, f"{key}_events", events)
    written = {**chapters, "final": [final]} if final else chapters
    last = [key for key, results in written.items() if results][-1]
    for key, results in written.items():
        ids = ["final"] if key == "final" else [result.event_id for result in results]
        state.chapters[key] = ChapterAnswer(
            events=[
                EventStory(
                    event_id=event_id,
                    introduction="" if event_id == "main1" else "Снова.",
                    lines=[
                        StoryLine(role="m1", text="Я"),
                        StoryLine(role="narrator", text="Было."),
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
    state = game(bunker(event(), event(roll=1)), bunker(event()), check(), length="detailed")
    turn = ["system: Успех.", "*success", "doctor: Я", "narrator: Было."]
    chance = "system: Шанс успеха: шестьдесят процентов. Нужно выбросить от одного до шестидесяти."

    assert heard(state)[1:] == [
        "*transition",
        "system: Основной бункер.",
        "system: Событие первое. Третий день в бункере. Беда 1.",
        "narrator: Ой.",
        chance,
        "*dice",
        "system: Выпало сорок два.",
        *turn,
        "*transition",
        "system: Событие второе. Вторая неделя в бункере. Беда 2.",
        "narrator: Снова.",
        chance,
        "*dice",
        "system: Выпала единица.",
        *turn,
        "system: Основной бункер выстоял.",
        "*transition",
        "system: Резервный бункер.",
        "narrator: Старый подвал.",
        "system: Событие первое. Третий день в бункере. Беда 1.",
        "narrator: Снова.",
        chance,
        "*dice",
        "system: Выпало сорок два.",
        *turn,
        "system: Резервный бункер выстоял.",
        "*transition",
        "system: Финал. Второй год. Перевал.",
        "narrator: Снова.",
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
        (
            event(Outcome.FAILURE, lives=2, consequence=Consequence(id="c", text="сырость")),
            "Осталось две жизни. Последствие: сырость.",
        ),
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
            "Все карты вместе дают предел: плюс тридцать пять. Выше шанс быть не может.",
        ),
        ({"base_chance": 20, "modifiers_total": -35, "chance": 5}, "Ниже шанс быть не может."),
    ],
)
def test_chance(values: dict[str, int], expected: str) -> None:
    assert expected in spoken(game(bunker(event(**values))))


def modifiers(*values: int) -> list[Modifier]:
    return [
        Modifier(source_id=str(number), value=value, reason=f"карта {abs(value)}.")
        for number, value in enumerate(values)
    ]


@pytest.mark.parametrize(
    ("length", "values", "expected"),
    [
        (
            "detailed",
            (4, -8, 15, -20, 6),
            "Что помогает: карта 15, плюс пятнадцать; карта 6, плюс шесть; карта 4, плюс четыре."
            " Что мешает: карта 20, минус двадцать; карта 8, минус восемь. Нужно",
        ),
        (
            "normal",
            (4, -8, 15, -20, 6),
            "Карта 15: плюс пятнадцать. Что мешает: карта 20, минус двадцать; карта 8, минус"
            " восемь. Остальные карты вместе: плюс десять.",
        ),
        # The strongest on both sides, even if others are stronger.
        (
            "brief",
            (4, -20, -9, -8),
            "Карта 4: плюс четыре. Карта 20: минус двадцать. Остальные карты вместе: минус"
            " семнадцать.",
        ),
        ("brief", (9, 7, -8, 8), "Остальные карты вместе: плюс пятнадцать."),
        ("brief", (9, 8, 7, 5, -5, -7), "Карта 9: плюс девять. Карта 7: минус семь."),
        ("normal", (9, 8, -7, 5, -5), "Остальные карты вместе ничего не меняют."),
        # One card is not worth a sum.
        ("brief", (9, 7, 5), "Что помогает: карта 9, плюс девять; карта 7, плюс семь; карта 5,"),
    ],
)
def test_the_strongest_cards_are_named(length: str, values: tuple, expected: str) -> None:
    result = event(modifiers=modifiers(*values), modifiers_total=sum(values))
    text = spoken(game(bunker(result), length=length))
    assert expected in text
    assert "предел" not in text


@pytest.mark.parametrize("length", LENGTHS)
def test_capped_cards_are_explained(length: str) -> None:
    result = event(modifiers=modifiers(-20, -20, -10, -8), modifiers_total=-45, chance=5)
    text = spoken(game(bunker(result), length=length))
    assert "Все карты вместе дают предел: минус сорок пять." in text
    assert ("Нужно выбросить" in text) == (length == "detailed")


def test_brief_track_has_fewer_fixed_parts() -> None:
    results = [event(), event()]
    state = game(bunker(*results), length="brief")
    lines = heard(state)
    assert lines[0].endswith("Успех, если число не больше шанса.")
    assert "system: Вторая неделя в бункере. Беда 2." in lines
    assert lines.count("*transition") == 2  # before the bunker and before the epilogue
    assert lines.count("*dice") == 2 and lines.count("system: Выпало сорок два.") == 2


@pytest.mark.parametrize(
    ("settings", "expected"),
    [
        ({}, "От одного до пяти: критический успех. От девяноста шести до ста: критический"),
        ({"critical_success_max": 1, "critical_failure_min": 100}, "Единица: крит"),
        (
            {"critical_success_max": 0, "critical_failure_min": 100},
            "шанса. Сто: критический провал.",
        ),
        ({"critical_success_max": 0, "critical_failure_min": 101}, "не больше шанса."),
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
