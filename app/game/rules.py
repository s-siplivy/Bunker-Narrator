"""Rules of the game: chances, rolls and what follows from them.

The LLM output that comes in here is untrusted: anything unknown, repeated or out of range is
ignored or clamped.
"""

from collections.abc import Iterable
from random import Random

from app.game.models import (
    BunkerResult,
    BunkerSetup,
    Character,
    CheckResult,
    Consequence,
    EventAssessment,
    EventResult,
    Modifier,
    Outcome,
    Reward,
    RewardKind,
    SimulationResult,
    Trait,
    TraitKind,
)
from app.game.settings import IGNORED_EFFECT, GameSettings


def simulate_bunkers(
    main: BunkerSetup, reserve: BunkerSetup, settings: GameSettings, rng: Random
) -> SimulationResult:
    """Play all events of both bunkers. A reserve bunker without characters is skipped.

    Raises ValueError when the main team is empty, a played bunker has too few events or an id is
    used twice. Events above the configured number are ignored.
    """
    if not main.characters:
        raise ValueError("the main team is empty")
    for setup in (main, reserve):
        # Fewer events would silently make the bunker easier.
        if setup.characters and len(setup.events) < settings.events_per_bunker:
            raise ValueError(f"too few events: {len(setup.events)} of {settings.events_per_bunker}")
    _require_unique_ids(main, reserve)
    return SimulationResult(
        main=_simulate_bunker(main, settings.main_base_chance, settings, rng),
        reserve=_simulate_bunker(reserve, settings.reserve_base_chance, settings, rng)
        if reserve.characters
        else None,
    )


def play_final(
    simulation: SimulationResult, modifiers: list[Modifier], settings: GameSettings, rng: Random
) -> CheckResult | None:
    """Roll the final with everything that is left. None when all bunkers are lost."""
    bunkers = simulation.surviving_bunkers
    if not bunkers:
        return None
    sources = {
        source
        for b in bunkers
        for source in _available_sources(b.survivors, b.inventory, b.consequences)
    }
    harms = {c.id for b in bunkers for c in b.consequences}
    return _check(settings.final_base_chance, modifiers, sources, harms, settings, rng)


def _simulate_bunker(
    setup: BunkerSetup, base_chance: int, settings: GameSettings, rng: Random
) -> BunkerResult:
    # Copies: the setup stays as it was, and items are kept apart from their owners.
    living = [
        c.model_copy(update={"traits": [t for t in c.traits if t.kind == TraitKind.PERSONAL]})
        for c in setup.characters
    ]
    inventory = [t for c in setup.characters for t in c.traits if t.kind == TraitKind.ITEM]
    consequences: list[Consequence] = []
    lives = settings.lives_per_bunker
    assessments: dict[str, EventAssessment] = {}
    for assessment in setup.assessments:
        assessments.setdefault(assessment.event_id, assessment)

    results: list[EventResult] = []
    for event in setup.events[: settings.events_per_bunker]:
        assessment = assessments.get(event.id) or EventAssessment(event_id=event.id)
        participants = [c for c in living if c.id in assessment.participants]
        check = _check(
            base_chance,
            assessment.modifiers,
            _available_sources(living, inventory, consequences),
            {c.id for c in consequences},
            settings,
            rng,
        )
        result = EventResult(
            **dict(check),
            event_id=event.id,
            participants=[c.id for c in participants],
            lives_left=lives if check.outcome.is_success else lives - 1,
        )
        results.append(result)
        lives = result.lives_left

        if check.outcome == Outcome.CRITICAL_SUCCESS and event.reward:
            result.reward = event.reward
            if event.reward.kind == RewardKind.SKILL:
                holder = rng.choice(participants or living)
                holder.traits.append(_as_trait(event.reward, TraitKind.PERSONAL))
                result.reward_holder = holder.id
            else:
                inventory.append(_as_trait(event.reward, TraitKind.ITEM))
        elif check.outcome == Outcome.CRITICAL_FAILURE and settings.characters_can_die:
            victim = rng.choice(participants or living)
            living.remove(victim)
            result.died = victim.id

        if lives == 0 or not living:
            return BunkerResult(
                events=results, lives_left=lives, lost=True, survivors=[], inventory=[]
            )
        # Only now: a lost bunker has nothing left that could be damaged.
        if not check.outcome.is_success and event.consequence:
            result.consequence = event.consequence
            consequences.append(event.consequence)
    return BunkerResult(
        events=results,
        lives_left=lives,
        lost=False,
        survivors=living,
        inventory=inventory,
        consequences=consequences,
    )


def _check(
    base_chance: int,
    modifiers: list[Modifier],
    sources: set[str],
    harms: set[str],
    settings: GameSettings,
    rng: Random,
) -> CheckResult:
    """Compute the chance from the available sources and roll. Sources in harms cannot help."""
    counted: dict[str, Modifier] = {}
    for modifier in modifiers:
        if modifier.source_id in sources and modifier.source_id not in counted:
            value = _clamp(modifier.value, -settings.modifier_limit, settings.modifier_limit)
            if abs(value) > IGNORED_EFFECT and not (value > 0 and modifier.source_id in harms):
                counted[modifier.source_id] = modifier.model_copy(update={"value": value})
    total = _clamp(
        sum(m.value for m in counted.values()),
        -settings.modifiers_total_limit,
        settings.modifiers_total_limit,
    )
    chance = _clamp(base_chance + total, settings.lowest_chance, settings.highest_chance)
    roll = rng.randint(1, 100)
    return CheckResult(
        base_chance=base_chance,
        modifiers=list(counted.values()),
        modifiers_total=total,
        chance=chance,
        roll=roll,
        outcome=_outcome(roll, chance, settings),
    )


def _outcome(roll: int, chance: int, settings: GameSettings) -> Outcome:
    if roll <= settings.critical_success_max:
        return Outcome.CRITICAL_SUCCESS
    if roll >= settings.critical_failure_min:
        return Outcome.CRITICAL_FAILURE
    return Outcome.SUCCESS if roll <= chance else Outcome.FAILURE


def _available_sources(
    living: Iterable[Character], inventory: Iterable[Trait], consequences: Iterable[Consequence]
) -> set[str]:
    traits = {t.id for c in living for t in c.traits}
    return traits | {t.id for t in inventory} | {c.id for c in consequences}


def _as_trait(reward: Reward, kind: TraitKind) -> Trait:
    return Trait(id=reward.id, kind=kind, text=reward.text)


def _clamp(value: int, low: int, high: int) -> int:
    return max(low, min(high, value))


def _require_unique_ids(*setups: BunkerSetup) -> None:
    """A shared id would let a lost card count through another one."""
    seen: set[str] = set()
    for setup in setups:
        rewards = [e.reward for e in setup.events if e.reward]
        consequences = [e.consequence for e in setup.events if e.consequence]
        traits = [t for c in setup.characters for t in c.traits]
        for item in [*setup.characters, *traits, *setup.events, *rewards, *consequences]:
            if item.id in seen:
                raise ValueError(f"id used twice: {item.id}")
            seen.add(item.id)
