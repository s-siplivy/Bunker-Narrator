"""The audio track as a list of lines, pauses and effects.

All numbers and results are spoken by the system voice, and its lines are built here from the saved
results. So the audio cannot tell another outcome than the dice.
"""

from collections.abc import Iterator

from app.game.models import CheckResult, EventResult, Outcome, RewardKind
from app.game.settings import GameSettings
from app.llm.schemas import NARRATOR, StoryLine
from app.pipeline.chapters import Chapter, PlayedEvent, played_chapters
from app.pipeline.lengths import LENGTHS
from app.pipeline.state import SessionState
from app.speech.effects import Effect
from app.speech.numbers import PERCENT, cardinal, counted, ordinal, plural
from app.speech.recording import Item, Line, Pause
from app.speech.voices import NARRATOR_VOICE, SYSTEM_VOICE

BUNKERS = {"main": "Основной бункер", "reserve": "Резервный бункер"}
OUTCOMES = {
    Outcome.CRITICAL_SUCCESS: ("Критический успех!", Effect.CRITICAL_SUCCESS),
    Outcome.SUCCESS: ("Успех.", Effect.SUCCESS),
    Outcome.FAILURE: ("Провал.", Effect.FAILURE),
    Outcome.CRITICAL_FAILURE: ("Критический провал!", Effect.CRITICAL_FAILURE),
}

SHORT, NORMAL, LONG = Pause(0.3), Pause(0.45), Pause(0.7)


def build_track(state: SessionState) -> list[Item]:
    """Put the whole game into the order in which it is heard. The stories must be written."""
    names = {c.id: c.name for team in (state.main, state.reserve) for c in team.characters}
    chapters = played_chapters(state)
    items = [SHORT, *_system(_rules(state.settings))]
    for chapter in chapters:
        items += [LONG, Effect.TRANSITION, SHORT]
        if chapter.key in BUNKERS:
            items += _system(f"{BUNKERS[chapter.key]}.")
        # The shelter of the main bunker is on a card, that of the reserve one was invented.
        if chapter.key == "reserve":
            items += _narrator(chapter.shelter)
        for number, played in enumerate(chapter.events, 1):
            if number > 1:
                items += [LONG, Effect.TRANSITION, SHORT]
            is_final = chapter.key == "final"
            items += _system(
                f"{'Финал' if is_final else f'Событие {ordinal(number, "е")}'}."
                f" {played.event.title}."
            )
            items += _event(state, played, names)
        items += _ending(chapter)
    if not any(chapter.key == "final" for chapter in chapters):
        items += [*_system("Игра проиграна.")]
    for chapter in chapters:
        if chapter.epilogue:
            items += [LONG, Effect.TRANSITION, SHORT, *_system("Эпилог.")]
            items += _story(state, chapter.epilogue)
    return [*items, LONG]


def _event(state: SessionState, played: PlayedEvent, names: dict[str, str]) -> Iterator[Item]:
    result = played.result
    meaning, effect = OUTCOMES[result.outcome]
    yield from _narrator(played.event.description)
    yield from _system(_chance(result, state.settings, LENGTHS[state.length].reasons))
    yield Effect.DICE
    yield NORMAL
    yield from _system(
        "Выпала единица." if result.roll == 1 else f"Выпало {cardinal(result.roll)}."
    )
    yield from _system(meaning)
    yield effect
    yield SHORT
    yield from _story(state, played.lines)
    yield from _system(_changes(result, names))


def _rules(settings: GameSettings) -> str:
    """Explain the roll; critical results only as far as they are switched on."""
    text = "Судьбу каждого события решает бросок от одного до ста."
    if settings.critical_success_max >= 1:
        text += f" {_range(1, settings.critical_success_max)}: критический успех."
    if settings.critical_failure_min <= 100:
        text += f" {_range(settings.critical_failure_min, 100)}: критический провал."
    return text


def _range(low: int, high: int) -> str:
    if low == high:
        return "Единица" if low == 1 else cardinal(low).capitalize()
    return f"От {cardinal(low, genitive=True)} до {cardinal(high, genitive=True)}"


def _chance(result: CheckResult, settings: GameSettings, reason_count: int) -> str:
    """Tell the chance, the cards that changed it most, and what has to be rolled."""
    sentences = [f"Шанс успеха: {counted(result.chance, PERCENT)}."]
    for modifier in sorted(result.modifiers, key=lambda m: -abs(m.value))[:reason_count]:
        reason = modifier.reason.strip().rstrip(".,:;!")
        reason = reason[:1].upper() + reason[1:]
        sentences.append(f"{reason}: {_signed(modifier.value)}.")
    # Limits are told, otherwise the reasons would not add up to the chance.
    if sum(modifier.value for modifier in result.modifiers) != result.modifiers_total:
        sentences.append(f"Все карты вместе: {_signed(result.modifiers_total)}.")
    computed = result.base_chance + result.modifiers_total
    if computed > settings.highest_chance:
        sentences.append("Выше шанс быть не может.")
    elif computed < settings.lowest_chance:
        sentences.append("Ниже шанс быть не может.")

    # Critical successes lie below the chance and critical failures above it, see GameSettings.
    if result.chance == 0:
        sentences.append("Успех невозможен.")
    elif result.chance == 100:
        sentences.append("Успех обеспечен.")
    elif result.chance == 1:
        sentences.append("Нужно выбросить единицу.")
    else:
        sentences.append(f"Нужно выбросить {_range(1, result.chance).lower()}.")
    return " ".join(sentences)


def _signed(value: int) -> str:
    return f"{'минус' if value < 0 else 'плюс'} {cardinal(abs(value))}"


def _changes(result: CheckResult, names: dict[str, str]) -> str:
    """Tell what the event changed; empty if nothing."""
    if not isinstance(result, EventResult):
        return ""
    sentences = []
    if not result.outcome.is_success:
        sentences.append(_lives(result.lives_left))
    if result.died:
        sentences.append(f"Погибает {names[result.died]}.")
    if result.reward and result.reward.kind == RewardKind.SKILL:
        sentences.append(f"Новое умение: {result.reward.text}.")
        if result.reward_holder:
            sentences.append(f"Его получает {names[result.reward_holder]}.")
    elif result.reward:
        sentences.append(f"Бункер получает: {result.reward.text}.")
    return " ".join(sentences)


def _lives(left: int) -> str:
    if left == 0:
        return "Бункер теряет последнюю жизнь."
    verb = plural(left, ("Осталась", "Осталось", "Осталось"))
    return f"Бункер теряет жизнь. {verb} {counted(left, ('жизнь', 'жизни', 'жизней'), 'f')}."


def _ending(chapter: Chapter) -> list[Item]:
    if chapter.key not in BUNKERS:
        return []
    text = f"{BUNKERS[chapter.key]} {'погиб' if chapter.lost else 'выстоял'}."
    last = chapter.events[-1].result
    if chapter.lost and isinstance(last, EventResult) and last.lives_left:
        text = f"Живых не осталось. {text}"
    return [NORMAL, *_system(text)]


def _story(state: SessionState, lines: list[StoryLine]) -> Iterator[Item]:
    for line in lines:
        yield Line(line.text, NARRATOR_VOICE if line.role == NARRATOR else state.voices[line.role])
        yield NORMAL


def _narrator(text: str) -> list[Item]:
    return [Line(text, NARRATOR_VOICE), NORMAL]


def _system(text: str) -> list[Item]:
    return [Line(text, SYSTEM_VOICE), NORMAL] if text else []
