"""The finished game as the result page shows it."""

from typing import Any

from app.game.models import CheckResult, EventResult, Outcome, RewardKind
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
    can_die = state.settings.characters_can_die
    return [_chapter(chapter, names, can_die) for chapter in played_chapters(state)]


def _chapter(chapter: Chapter, names: dict[str, str], can_die: bool) -> dict[str, Any]:
    ending = ""
    if chapter.key != "final":
        ending = describe_end(chapter, "Бункер", can_die)
    return {
        "key": chapter.key,
        "title": TITLES[chapter.key],
        # The shelter of the main bunker is on a card, that of the reserve one was invented.
        "shelter": chapter.shelter if chapter.key == "reserve" else "",
        "events": [_event(event, names) for event in chapter.events],
        "ending": ending,
        "epilogue": _lines(chapter.epilogue, names),
    }


def _event(played: PlayedEvent, names: dict[str, str]) -> dict[str, Any]:
    result = played.result
    helps, harms = split_modifiers(result)
    return {
        "time": describe_time(played.event.time).capitalize(),
        "title": played.event.title,
        "introduction": played.introduction,
        "result": result,
        "modifiers": helps + harms,
        "outcome": OUTCOMES[result.outcome],
        "lines": _lines(played.lines, names),
        "changes": _changes(result, names),
    }


def _changes(result: CheckResult, names: dict[str, str]) -> list[str]:
    changes = []
    if not isinstance(result, EventResult):
        return changes
    if not result.outcome.is_success:
        changes.append(f"Осталось жизней: {result.lives_left}")
    if result.died:
        changes.append(f"Погибает {names[result.died]}")
    if result.reward and result.reward.kind == RewardKind.SKILL:
        holder = names[result.reward_holder] if result.reward_holder else ""
        changes.append(f"Новое умение: {result.reward.text} ({holder})")
    elif result.reward:
        changes.append(f"Получено: {result.reward.text}")
    if result.consequence:
        changes.append(f"Последствие: {result.consequence.text}")
    return changes


def _lines(lines: list[StoryLine], names: dict[str, str]) -> list[dict[str, str]]:
    return [
        {"speaker": "" if line.role == NARRATOR else names[line.role], "text": line.text}
        for line in lines
    ]
