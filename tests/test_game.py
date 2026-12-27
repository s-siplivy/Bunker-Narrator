"""Game rules with a scripted random source."""

from collections.abc import Sequence
from pathlib import Path
from random import Random

import pytest
from pydantic import ValidationError

from app.core import db
from app.core.settings import load_settings, save_settings
from app.game.models import (
    BunkerResult,
    BunkerSetup,
    Character,
    CheckResult,
    Consequence,
    Event,
    EventAssessment,
    EventTime,
    Gender,
    Modifier,
    Outcome,
    Reward,
    RewardKind,
    SimulationResult,
    TimeUnit,
    Trait,
    TraitKind,
)
from app.game.rules import play_final, simulate_bunkers
from app.game.settings import GameSettings

CRIT_WIN, WIN, FAIL, CRIT_FAIL = 1, 30, 95, 100


class ScriptedRandom(Random):
    """Returns the given rolls; picks the last option and remembers what it could choose from."""

    def __init__(self, *rolls: int) -> None:
        super().__init__()
        self.rolls = list(rolls)
        self.options: list[list[str]] = []

    def randint(self, a: int, b: int) -> int:
        assert (a, b) == (1, 100)
        return self.rolls.pop(0)

    def choice(self, seq: Sequence):
        self.options.append([c.id for c in seq])
        return seq[-1]


def character(name: str) -> Character:
    """A character with one personal trait and one item."""
    return Character(
        id=name,
        name=name,
        gender=Gender.FEMALE,
        traits=[
            Trait(id=f"{name}-job", kind=TraitKind.PERSONAL, text="врач"),
            Trait(id=f"{name}-bag", kind=TraitKind.ITEM, text="аптечка"),
        ],
    )


def mod(source_id: str, value: int = 10) -> Modifier:
    return Modifier(source_id=source_id, value=value, reason=f"из-за {source_id}")


def assess(number: int, *modifiers: Modifier, who: Sequence[str] = ()) -> EventAssessment:
    return EventAssessment(event_id=f"e{number}", participants=list(who), modifiers=list(modifiers))


def setup(
    *assessments: EventAssessment,
    team: str = "ab",
    prefix: str = "",
    reward: RewardKind = RewardKind.ITEM,
    events: int = 5,
) -> BunkerSetup:
    return BunkerSetup(
        characters=[character(name) for name in team],
        events=[
            Event(
                id=f"{prefix}e{n}",
                title="Потоп",
                description="Вода прибывает.",
                reward=Reward(id=f"{prefix}r{n}", kind=reward, text="насос"),
                consequence=Consequence(id=f"{prefix}c{n}", text="сырость"),
            )
            for n in range(1, events + 1)
        ],
        assessments=list(assessments),
    )


def play(bunker: BunkerSetup, rng: Random, **settings) -> BunkerResult:
    """Simulate the main bunker alone."""
    return simulate_bunkers(bunker, BunkerSetup(), GameSettings(**settings), rng).main


def play_one(roll: int, *modifiers: Modifier, **settings) -> CheckResult:
    bunker = setup(assess(1, *modifiers), events=1)
    return play(bunker, ScriptedRandom(roll), events_per_bunker=1, **settings).events[0]


# Settings


def test_settings_defaults() -> None:
    assert GameSettings().model_dump() == {
        "events_per_bunker": 5,
        "lives_per_bunker": 3,
        "main_base_chance": 50,
        "reserve_base_chance": 35,
        "final_base_chance": 45,
        "modifier_limit": 25,
        "modifiers_total_limit": 45,
        "lowest_chance": 5,
        "highest_chance": 95,
        "critical_success_max": 5,
        "critical_failure_min": 96,
        "characters_can_die": True,
    }


@pytest.mark.parametrize(
    "changes",
    [
        {"lowest_chance": 4},
        {"critical_success_max": 6},
        {"highest_chance": 96},
        {"critical_failure_min": 95},
        {"lowest_chance": 60, "highest_chance": 50},
        {"lives_per_bunker": 0},
        {"events_per_bunker": 0},
        {"modifier_limit": -1},
    ],
)
def test_settings_reject_contradictions(changes: dict[str, int]) -> None:
    with pytest.raises(ValidationError):
        GameSettings(**changes)


def test_settings_work_with_the_store(tmp_path: Path) -> None:
    path = tmp_path / "test.db"
    db.init_db(path)
    with db.connect(path) as conn:
        save_settings(conn, b"key", "game", GameSettings, {"lives_per_bunker": 4})
        assert load_settings(conn, b"key", "game", GameSettings) == GameSettings(lives_per_bunker=4)


# Chance and roll


@pytest.mark.parametrize(
    ("roll", "outcome"),
    [
        (1, Outcome.CRITICAL_SUCCESS),
        (5, Outcome.CRITICAL_SUCCESS),
        (6, Outcome.SUCCESS),
        (60, Outcome.SUCCESS),
        (61, Outcome.FAILURE),
        (95, Outcome.FAILURE),
        (96, Outcome.CRITICAL_FAILURE),
        (100, Outcome.CRITICAL_FAILURE),
    ],
)
def test_outcomes_at_chance_60(roll: int, outcome: Outcome) -> None:
    result = play_one(roll, mod("a-job", 10))
    assert (result.base_chance, result.chance, result.roll) == (50, 60, roll)
    assert result.outcome == outcome


def test_one_modifier_is_clamped_before_the_sum() -> None:
    result = play_one(WIN, mod("a-job", 1000), mod("b-job", -5))
    assert [m.value for m in result.modifiers] == [25, -5]
    assert result.modifiers[0].reason == "из-за a-job"
    assert (result.modifiers_total, result.chance) == (20, 70)


def test_one_negative_modifier_is_clamped() -> None:
    result = play_one(WIN, mod("a-job", -1000))
    assert ([m.value for m in result.modifiers], result.chance) == ([-25], 25)


@pytest.mark.parametrize(("value", "total", "chance"), [(15, 45, 95), (-15, -45, 5)])
def test_sum_of_modifiers_is_clamped(value: int, total: int, chance: int) -> None:
    sources = ("a-job", "a-bag", "b-job", "b-bag")
    result = play_one(WIN, *(mod(source, value) for source in sources))
    assert (result.modifiers_total, result.chance) == (total, chance)


@pytest.mark.parametrize(("base", "value", "chance"), [(90, 15, 95), (10, -15, 5)])
def test_chance_is_clamped(base: int, value: int, chance: int) -> None:
    assert play_one(WIN, mod("a-job", value), main_base_chance=base).chance == chance


def test_unknown_repeated_and_zero_modifiers_do_not_count() -> None:
    result = play_one(
        WIN, mod("nobody"), mod("a"), mod("a-job", 5), mod("a-job", 9), mod("b-job", 0), mod("r1")
    )
    assert [(m.source_id, m.value) for m in result.modifiers] == [("a-job", 5)]
    assert result.chance == 55


def test_only_effects_above_three_points_count() -> None:
    values = {"a-job": 3, "a-bag": -3, "b-job": 4, "b-bag": -4}
    result = play_one(WIN, *(mod(source, value) for source, value in values.items()))
    assert [m.value for m in result.modifiers] == [4, -4]


def test_first_assessment_of_an_event_wins() -> None:
    bunker = setup(assess(1, mod("a-job", 5)), assess(1, mod("a-job", 9)))
    assert play(bunker, ScriptedRandom(*[WIN] * 5)).events[0].chance == 55


# Course of a bunker


def test_success_changes_nothing() -> None:
    result = play(setup(), ScriptedRandom(*[WIN] * 5))
    assert len(result.events) == 5
    assert (result.lives_left, result.lost) == (3, False)
    assert [c.id for c in result.survivors] == ["a", "b"]
    assert [t.id for t in result.inventory] == ["a-bag", "b-bag"]
    assert all(e.reward is None and e.died is None for e in result.events)


def test_failure_costs_a_life_and_nobody_dies() -> None:
    result = play(setup(), ScriptedRandom(FAIL, WIN, WIN, WIN, WIN))
    assert [e.lives_left for e in result.events] == [2, 2, 2, 2, 2]
    assert len(result.survivors) == 2


def test_critical_failure_kills_a_living_participant() -> None:
    rng = ScriptedRandom(CRIT_FAIL, WIN, WIN, WIN, WIN)
    bunker = setup(assess(1, who=["b", "a", "b", "nobody"]), team="abc")
    result = play(bunker, rng)
    assert rng.options == [["a", "b"]]
    assert result.events[0].participants == ["a", "b"]
    assert (result.events[0].died, result.events[0].lives_left) == ("b", 2)
    assert [c.id for c in result.survivors] == ["a", "c"]


def test_without_living_participants_anybody_alive_can_die() -> None:
    rng = ScriptedRandom(CRIT_FAIL, CRIT_FAIL, WIN, WIN, WIN)
    result = play(setup(assess(1, who="b"), assess(2, who="b"), team="abc"), rng)
    assert rng.options == [["b"], ["a", "c"]]
    assert result.events[1].participants == []


def test_death_removes_personal_traits_but_keeps_items() -> None:
    rng = ScriptedRandom(CRIT_FAIL, WIN, WIN, WIN, WIN)
    bunker = setup(assess(1, who="a"), assess(2, mod("a-job", -9), mod("a-bag", 7)))
    result = play(bunker, rng)
    assert [m.source_id for m in result.events[1].modifiers] == ["a-bag"]
    assert "a-bag" in [t.id for t in result.inventory]


def test_deaths_can_be_switched_off() -> None:
    rng = ScriptedRandom(CRIT_FAIL, WIN, WIN, WIN, WIN)
    result = play(setup(), rng, characters_can_die=False)
    assert (result.events[0].died, result.lives_left) == (None, 2)
    assert len(result.survivors) == 2
    assert rng.options == []


def test_won_item_counts_only_in_later_events() -> None:
    rng = ScriptedRandom(CRIT_WIN, WIN, WIN, WIN, WIN)
    result = play(setup(assess(1, mod("r1")), assess(2, mod("r1"), mod("r2"))), rng)
    first, second = result.events[:2]
    assert (first.modifiers, first.reward.id, first.reward_holder) == ([], "r1", None)
    assert [m.source_id for m in second.modifiers] == ["r1"]
    assert "r1" in [t.id for t in result.inventory]


def test_consequence_harms_only_later_events() -> None:
    rng = ScriptedRandom(FAIL, WIN, CRIT_FAIL, WIN, WIN)
    harm = [mod("c1", -9), mod("c2", -9), mod("c3", -9)]
    result = play(setup(*(assess(n, *harm) for n in range(1, 6)), team="abc"), rng)
    counted = [[m.source_id for m in e.modifiers] for e in result.events]
    assert counted == [[], ["c1"], ["c1"], ["c1", "c3"], ["c1", "c3"]]
    happened = [e.consequence.id if e.consequence else None for e in result.events]
    assert happened == ["c1", None, "c3", None, None]
    assert [c.id for c in result.consequences] == ["c1", "c3"]


def test_consequence_cannot_help() -> None:
    result = play(setup(assess(2, mod("c1", 9), mod("a-job", 5))), ScriptedRandom(FAIL, *[WIN] * 4))
    assert [m.source_id for m in result.events[1].modifiers] == ["a-job"]
    final = play_final(
        SimulationResult(main=result), [mod("c1", 9)], GameSettings(), ScriptedRandom(WIN)
    )
    assert final.modifiers == []


def test_critical_success_without_a_reward_gains_nothing() -> None:
    bunker = setup()
    bunker.events[0].reward = None
    result = play(bunker, ScriptedRandom(CRIT_WIN, WIN, WIN, WIN, WIN))
    assert result.events[0].outcome == Outcome.CRITICAL_SUCCESS
    assert result.events[0].reward is None
    assert [t.id for t in result.inventory] == ["a-bag", "b-bag"]


def test_skill_goes_to_a_participant_and_dies_with_them() -> None:
    rng = ScriptedRandom(CRIT_WIN, WIN, CRIT_FAIL, WIN, WIN)
    bunker = setup(
        assess(1, who="a"),
        assess(2, mod("r1")),
        assess(3, who="a"),
        assess(4, mod("r1")),
        reward=RewardKind.SKILL,
    )
    result = play(bunker, rng)
    assert result.events[0].reward_holder == "a"
    assert result.events[1].chance == 60
    assert result.events[3].modifiers == []
    assert "r1" not in [t.id for t in result.inventory]


def test_skill_without_participants_goes_to_anybody_alive() -> None:
    rng = ScriptedRandom(CRIT_WIN, WIN, WIN, WIN, WIN)
    result = play(setup(reward=RewardKind.SKILL), rng)
    assert rng.options == [["a", "b"]]
    assert "r1" in [t.id for t in result.survivors[1].traits]


def test_bunker_without_lives_is_lost_with_everything() -> None:
    rng = ScriptedRandom(CRIT_WIN, FAIL, FAIL, FAIL, WIN)
    result = play(setup(), rng)
    assert rng.rolls == [WIN]
    assert len(result.events) == 4
    assert (result.lost, result.lives_left) == (True, 0)
    assert (result.survivors, result.inventory, result.consequences) == ([], [], [])
    assert result.events[1].consequence and result.events[-1].consequence is None


def test_bunker_without_living_characters_is_lost() -> None:
    result = play(setup(team="a"), ScriptedRandom(CRIT_FAIL))
    assert (result.lost, result.lives_left, len(result.events)) == (True, 2, 1)
    assert result.inventory == []


def test_only_the_configured_number_of_events_is_played() -> None:
    assert len(play(setup(), ScriptedRandom(WIN, WIN), events_per_bunker=2).events) == 2


def test_setup_is_not_changed() -> None:
    bunker = setup(assess(2, who="a"), reward=RewardKind.SKILL)
    before = bunker.model_copy(deep=True)
    play(bunker, ScriptedRandom(CRIT_WIN, CRIT_FAIL, WIN, WIN, WIN))
    assert bunker == before


# Both bunkers and the final


def both(*rolls: int) -> SimulationResult:
    """Two events per bunker, one character in each."""
    return simulate_bunkers(
        setup(team="a", events=2),
        setup(team="z", events=2, prefix="z"),
        GameSettings(lives_per_bunker=1, events_per_bunker=2),
        ScriptedRandom(*rolls),
    )


FINAL_MODIFIERS = [mod("a-job", 4), mod("a-bag", 5), mod("r1", 6), mod("z-job", 7), mod("zr1", 8)]


def test_reserve_bunker_has_its_own_chance() -> None:
    result = both(WIN, WIN, WIN, WIN)
    assert result.main.events[0].chance == 50
    assert result.reserve.events[0].chance == 35


def test_final_counts_survivors_and_items_of_both_bunkers() -> None:
    result = both(CRIT_WIN, WIN, CRIT_WIN, WIN)
    final = play_final(result, FINAL_MODIFIERS, GameSettings(), ScriptedRandom(65))
    assert (final.base_chance, final.modifiers_total, final.chance) == (45, 30, 75)
    assert final.outcome == Outcome.SUCCESS


def test_final_ignores_a_lost_bunker() -> None:
    result = both(FAIL, CRIT_WIN, WIN)
    final = play_final(result, FINAL_MODIFIERS, GameSettings(), ScriptedRandom(CRIT_FAIL))
    assert [m.source_id for m in final.modifiers] == ["z-job", "zr1"]
    assert final.outcome == Outcome.CRITICAL_FAILURE


def test_final_counts_what_the_failures_left() -> None:
    result = play(setup(), ScriptedRandom(FAIL, WIN, WIN, WIN, WIN))
    final = play_final(
        SimulationResult(main=result),
        [mod("c1", -10), mod("c2", -10)],
        GameSettings(),
        ScriptedRandom(WIN),
    )
    assert ([m.source_id for m in final.modifiers], final.chance) == (["c1"], 35)


def test_no_final_when_everything_is_lost() -> None:
    assert play_final(both(FAIL, FAIL), [], GameSettings(), ScriptedRandom()) is None


def test_empty_reserve_team_is_skipped() -> None:
    reserve = setup(team="", prefix="z")
    rng = ScriptedRandom(*[WIN] * 6)
    result = simulate_bunkers(setup(), reserve, GameSettings(), rng)
    assert result.reserve is None
    assert play_final(result, [mod("a-job")], GameSettings(), rng).chance == 55


def test_main_team_is_required() -> None:
    with pytest.raises(ValueError, match="main team"):
        simulate_bunkers(BunkerSetup(), setup(), GameSettings(), ScriptedRandom())


@pytest.mark.parametrize(("main", "reserve"), [(4, 5), (5, 4)])
def test_too_few_events_are_rejected(main: int, reserve: int) -> None:
    with pytest.raises(ValueError, match="too few events"):
        simulate_bunkers(
            setup(events=main),
            setup(team="z", prefix="z", events=reserve),
            GameSettings(),
            ScriptedRandom(),
        )


def test_repeated_ids_are_rejected() -> None:
    with pytest.raises(ValueError, match="twice"):
        simulate_bunkers(setup(), setup(team="z"), GameSettings(), ScriptedRandom())


@pytest.mark.parametrize(
    ("earlier", "later", "expected"),
    [
        ((3, "day"), (4, "day"), True),
        ((3, "day"), (3, "day"), False),
        ((7, "day"), (2, "week"), True),
        ((18, "day"), (3, "week"), True),  # days 15 to 21
        ((21, "day"), (3, "week"), False),
        ((3, "month"), (100, "day"), True),
        ((3, "month"), (70, "day"), False),
        ((40, "day"), (2, "month"), True),
        ((5, "week"), (2, "month"), True),
        ((12, "month"), (2, "year"), True),
        ((1, "year"), (13, "month"), True),
        ((14, "month"), (2, "year"), True),
        ((52, "week"), (1, "year"), True),
        ((52, "week"), (2, "year"), True),
        ((1, "year"), (12, "month"), False),
        ((9, "year"), (109, "month"), True),
    ],
)
def test_time_goes_on(earlier: tuple, later: tuple, expected: bool) -> None:
    first, second = (EventTime(amount=a, unit=TimeUnit(u)) for a, u in (earlier, later))
    assert second.is_after(first) == expected


def test_json_round_trip() -> None:
    bunker = setup(assess(1, mod("a-job"), who="a"), reward=RewardKind.SKILL)
    result = simulate_bunkers(
        bunker,
        setup(team="z", prefix="z"),
        GameSettings(),
        ScriptedRandom(CRIT_WIN, CRIT_FAIL, *[WIN] * 8),
    )
    assert BunkerSetup.model_validate_json(bunker.model_dump_json()) == bunker
    assert SimulationResult.model_validate_json(result.model_dump_json()) == result
