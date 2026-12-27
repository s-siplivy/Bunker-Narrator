"""What the result page tells about a finished game."""

import pytest

from app.game.models import (
    Character,
    Consequence,
    Modifier,
    Outcome,
    Reward,
    RewardKind,
)
from app.game.settings import GameSettings
from app.web.result import describe_game
from tests.test_track import bunker, check, event, game


def test_changes_and_summary() -> None:
    medicine = Reward(id="r", kind=RewardKind.SKILL, text="первая помощь")
    generator = Reward(id="g", kind=RewardKind.ITEM, text="генератор")
    main = bunker(
        event(Outcome.CRITICAL_SUCCESS, reward=medicine, reward_holder="m1"),
        event(Outcome.CRITICAL_SUCCESS, reward=generator),
        event(
            Outcome.CRITICAL_FAILURE,
            lives=2,
            died="m1",
            consequence=Consequence(id="c", text="сквозняк"),
        ),
    )
    main.survivors = [Character(id="m2", name="повар")]
    chapter, final = describe_game(game(main, final=check(Outcome.FAILURE)))

    assert [e["changes"] for e in chapter["events"]] == [
        [("reward", "Новое умение: первая помощь (врач)")],
        [("reward", "Бункер получает: генератор")],
        [
            ("death", "Погибает врач"),
            ("harm", "Последствие: сквозняк"),
            ("lives", "Осталось жизней: 2 из 3"),
        ],
    ]
    assert chapter["is_good"] and chapter["ending"] == "Бункер выстоял."
    assert chapter["facts"] == [
        ("Осталось жизней", "2 из 3"),
        ("Погибли в событиях", "врач («Беда 3»)"),
        ("Выжили", "повар"),
        ("Добыли", "первая помощь (врач); генератор"),
    ]
    assert not final["is_good"] and final["ending"] == "Финал провален." and not final["facts"]


@pytest.mark.parametrize(
    ("values", "total", "is_capped", "sides"),
    [
        ((20, 18, -5), 33, False, "за +38, против −5"),
        ((25, 25, 25), 45, True, "за +75"),
        ((), 0, False, ""),
    ],
)
def test_cards_of_an_event(values: tuple, total: int, is_capped: bool, sides: str) -> None:
    cards = [Modifier(source_id=str(n), value=v, reason="-") for n, v in enumerate(values)]
    [chapter] = describe_game(game(bunker(event(modifiers=cards, modifiers_total=total))))
    shown = chapter["events"][0]
    assert (shown["sides"], shown["is_capped"]) == (sides, is_capped)
    assert shown["total"] == f"+{total}" and len(shown["modifiers"]) == len(values)


@pytest.mark.parametrize(
    ("chance", "outcome", "target"),
    [
        (0, Outcome.FAILURE, "успех невозможен"),
        (60, Outcome.SUCCESS, "нужно не больше 60"),
        (100, Outcome.SUCCESS, "успех обеспечен"),
        (60, Outcome.CRITICAL_SUCCESS, "нужно не больше 60, критический успех — до 7"),
        (60, Outcome.CRITICAL_FAILURE, "нужно не больше 60, критический провал — от 90"),
    ],
)
def test_what_had_to_be_rolled(chance: int, outcome: Outcome, target: str) -> None:
    state = game(bunker(event(outcome, chance=chance)))
    state.settings = GameSettings(
        critical_success_max=7, critical_failure_min=90, lowest_chance=10, highest_chance=80
    )
    [chapter] = describe_game(state)
    assert chapter["events"][0]["target"] == target
