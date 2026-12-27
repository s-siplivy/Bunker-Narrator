"""The played game as chapters: every event with its result and, once written, its story.

Used for writing the stories, for the audio track and for showing the game.
"""

from dataclasses import dataclass, field

from app.game.models import (
    BunkerResult,
    Character,
    CheckResult,
    Consequence,
    Event,
    EventResult,
    EventTime,
    Modifier,
    TimeUnit,
    Trait,
)
from app.llm.schemas import StoryLine
from app.pipeline.state import SessionState
from app.speech.numbers import ordinal

TIME_UNITS = {
    TimeUnit.DAY: ("й", "день"),
    TimeUnit.WEEK: ("я", "неделя"),
    TimeUnit.MONTH: ("й", "месяц"),
    TimeUnit.YEAR: ("й", "год"),
}


@dataclass(frozen=True)
class PlayedEvent:
    event: Event
    result: CheckResult  # an EventResult in a bunker, a plain CheckResult in the final
    introduction: str  # heard before the roll
    lines: list[StoryLine] = field(default_factory=list)


@dataclass(frozen=True)
class Chapter:
    """A bunker, or the final with the survivors of both bunkers."""

    key: str  # "main", "reserve" or "final"
    shelter: str
    characters: list[Character]  # those who are alive at the start
    inventory: list[Trait]  # only for the final; before it, items are cards of the characters
    consequences: list[Consequence]  # only for the final; before it, they are part of the results
    events: list[PlayedEvent]  # skipped events are left out
    lost: bool
    epilogue: list[StoryLine] = field(default_factory=list)


def played_chapters(state: SessionState) -> list[Chapter]:
    """Return the chapters in story order. The bunkers must be simulated."""
    simulation = state.simulation
    if simulation is None:
        return []
    chapters = [
        _bunker(
            state, "main", state.shelter, state.main.characters, state.main_events, simulation.main
        )
    ]
    if simulation.reserve:
        chapters.append(
            _bunker(
                state,
                "reserve",
                state.reserve_shelter,
                state.reserve.characters,
                state.reserve_events,
                simulation.reserve,
            )
        )
    if state.final and state.final_event:
        bunkers = simulation.surviving_bunkers
        chapters.append(
            Chapter(
                key="final",
                shelter="",
                characters=[c for b in bunkers for c in b.survivors],
                inventory=[item for b in bunkers for item in b.inventory],
                consequences=[harm for b in bunkers for harm in b.consequences],
                events=[_event(state, "final", state.final_event, state.final)],
                lost=False,
                epilogue=_epilogue(state, "final"),
            )
        )
    return chapters


def describe_end(chapter: Chapter, name: str, characters_can_die: bool) -> str:
    """Say in Russian how a bunker ended. A lost one takes everybody with it."""
    if not chapter.lost:
        return f"{name} выстоял."
    if not characters_can_die:
        return f"{name} потерян, а с ним и вся группа."
    last = chapter.events[-1].result
    if isinstance(last, EventResult) and last.lives_left:
        return f"Живых не осталось. {name} погиб."
    return f"{name} погиб вместе со всеми, кто в нём был."


def describe_time(time: EventTime | None) -> str:
    """Say in Russian when an event happens: "третий месяц". Empty for games without times."""
    if time is None:
        return ""
    ending, noun = TIME_UNITS[time.unit]
    return f"{ordinal(time.amount, ending)} {noun}"


def split_modifiers(result: CheckResult) -> tuple[list[Modifier], list[Modifier]]:
    """Return everything that counted: what helps and what harms, the strongest first."""
    ranked = sorted(result.modifiers, key=lambda m: -abs(m.value))
    return [m for m in ranked if m.value > 0], [m for m in ranked if m.value < 0]


def named_modifiers(
    result: CheckResult, limit: int
) -> tuple[list[Modifier], list[Modifier], list[Modifier]]:
    """Return what helps and what harms, as far as the listeners hear it by name, and the rest.

    The strongest are named, on both sides at least one. A rest of one is not worth a sum, so it is
    named too.
    """
    helps, harms = split_modifiers(result)
    if len(result.modifiers) <= limit + 1:
        return helps, harms, []
    first = [*helps[:1], *harms[:1]]
    others = sorted([*helps[1:], *harms[1:]], key=lambda m: -abs(m.value))
    named, rest = first + others[: limit - len(first)], others[limit - len(first) :]
    return [m for m in named if m.value > 0], [m for m in named if m.value < 0], rest


def _bunker(
    state: SessionState,
    key: str,
    shelter: str,
    characters: list[Character],
    events: list[Event],
    result: BunkerResult,
) -> Chapter:
    by_id = {event.id: event for event in events}
    return Chapter(
        key=key,
        shelter=shelter,
        characters=characters,
        inventory=[],
        consequences=[],
        events=[_event(state, key, by_id[r.event_id], r) for r in result.events],
        lost=result.lost,
        epilogue=_epilogue(state, key),
    )


def _event(state: SessionState, key: str, event: Event, result: CheckResult) -> PlayedEvent:
    written = state.chapters.get(key)
    stories = written.events if written else []
    story = next((story for story in stories if story.event_id == event.id), None)
    introduction = story.introduction.strip() if story else ""
    return PlayedEvent(
        event, result, introduction or event.description, story.lines if story else []
    )


def _epilogue(state: SessionState, key: str) -> list[StoryLine]:
    written = state.chapters.get(key)
    return written.epilogue if written else []
