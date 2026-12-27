"""The finished game as the result page shows it."""

from typing import Any

from app.game.models import BunkerResult, CheckResult, EventResult, Outcome, RewardKind
from app.game.settings import GameSettings
from app.llm.schemas import NARRATOR, StoryLine
from app.pipeline.chapters import (
    Chapter,
    PlayedEvent,
    describe_end,
    describe_time,
    played_chapters,
    split_modifiers,
)
from app.pipeline.state import SessionState

TITLES = {"main": "Основной бункер", "reserve": "Резервный бункер", "final": "Финал"}
OUTCOMES = {
    Outcome.CRITICAL_SUCCESS: "Критический успех",
    Outcome.SUCCESS: "Успех",
    Outcome.FAILURE: "Провал",
    Outcome.CRITICAL_FAILURE: "Критический провал",
}


def describe_game(state: SessionState) -> list[dict[str, Any]]:
    """Return the chapters with all texts, ready for the template."""
    names = {c.id: c.name for team in (state.main, state.reserve) for c in team.characters}
    return [_chapter(chapter, names, state) for chapter in played_chapters(state)]


def _chapter(chapter: Chapter, names: dict[str, str], state: SessionState) -> dict[str, Any]:
    is_final = chapter.key == "final"
    is_good = chapter.events[-1].result.outcome.is_success if is_final else not chapter.lost
    if is_final:
        ending = "Финал пройден." if is_good else "Финал провален."
    else:
        ending = describe_end(chapter, "Бункер", state.settings.characters_can_die)
    return {
        "key": chapter.key,
        "title": TITLES[chapter.key],
        # The shelter of the main bunker is on a card, that of the reserve one was invented.
        "shelter": chapter.shelter if chapter.key == "reserve" else "",
        "events": [_event(event, names, state.settings) for event in chapter.events],
        "ending": ending,
        "is_good": is_good,
        "facts": [] if is_final else _facts(chapter, names, state),
        "epilogue": _lines(chapter.epilogue, names),
    }


def _facts(chapter: Chapter, names: dict[str, str], state: SessionState) -> list[tuple[str, str]]:
    """Sum up a bunker as pairs of a label and a text, only those that have something to say."""
    simulation = state.simulation
    assert simulation
    bunker = simulation.main if chapter.key == "main" else simulation.reserve
    assert isinstance(bunker, BunkerResult)
    played = {e.event.id: e.event.title for e in chapter.events}
    died = [f"{names[r.died]} («{played[r.event_id]}»)" for r in bunker.events if r.died]
    won = [_reward(r, names) for r in bunker.events if r.reward]
    facts = {
        "Осталось жизней": f"{bunker.lives_left} из {state.settings.lives_per_bunker}",
        "Погибли в событиях": ", ".join(died),
        "Выжили": ", ".join(c.name for c in bunker.survivors),
        "Добыли": "; ".join(won),
    }
    return [(label, text) for label, text in facts.items() if text]


def _event(played: PlayedEvent, names: dict[str, str], settings: GameSettings) -> dict[str, Any]:
    result = played.result
    helps, harms = split_modifiers(result)
    total = sum(m.value for m in result.modifiers)
    return {
        "id": played.event.id,
        "time": describe_time(played.event.time).capitalize(),
        "title": played.event.title,
        "introduction": played.introduction,
        "result": result,
        "modifiers": [(_signed(m.value), m.reason) for m in helps + harms],
        "sides": ", ".join(
            f"{word} {_signed(sum(m.value for m in side))}"
            for word, side in (("за", helps), ("против", harms))
            if side
        ),
        "total": _signed(result.modifiers_total),
        "is_capped": total != result.modifiers_total,
        "target": _target(result, settings),
        "outcome": OUTCOMES[result.outcome],
        "lines": _lines(played.lines, names),
        "changes": _changes(result, names, settings.lives_per_bunker),
    }


def _target(result: CheckResult, settings: GameSettings) -> str:
    """Say what had to be rolled. Critical results never contradict it, see GameSettings."""
    certain = {0: "успех невозможен", 100: "успех обеспечен"}
    text = certain.get(result.chance, f"нужно не больше {result.chance}")
    if result.outcome == Outcome.CRITICAL_SUCCESS:
        text += f", критический успех — до {settings.critical_success_max}"
    elif result.outcome == Outcome.CRITICAL_FAILURE:
        text += f", критический провал — от {settings.critical_failure_min}"
    return text


def _changes(result: CheckResult, names: dict[str, str], max_lives: int) -> list[tuple[str, str]]:
    """Return pairs of a kind and a text, the most important first."""
    changes = []
    if not isinstance(result, EventResult):
        return changes
    if result.died:
        changes.append(("death", f"Погибает {names[result.died]}"))
    if result.reward:
        what = "Новое умение" if result.reward.kind == RewardKind.SKILL else "Бункер получает"
        changes.append(("reward", f"{what}: {_reward(result, names)}"))
    if result.consequence:
        changes.append(("harm", f"Последствие: {result.consequence.text}"))
    if not result.outcome.is_success:
        changes.append(("lives", f"Осталось жизней: {result.lives_left} из {max_lives}"))
    return changes


def _reward(result: EventResult, names: dict[str, str]) -> str:
    assert result.reward
    holder = f" ({names[result.reward_holder]})" if result.reward_holder else ""
    return result.reward.text + holder


def _signed(value: int) -> str:
    return f"{value:+d}".replace("-", "\N{MINUS SIGN}")


def _lines(lines: list[StoryLine], names: dict[str, str]) -> list[dict[str, str]]:
    return [
        {"speaker": "" if line.role == NARRATOR else names[line.role], "text": line.text}
        for line in lines
    ]
