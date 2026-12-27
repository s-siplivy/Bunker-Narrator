"""The played game as chapters: every event with its result and, once written, its story.

Used for writing the stories and for showing the game; the audio track needs the same.
"""

from dataclasses import dataclass, field

from app.game.models import BunkerResult, Character, CheckResult, Event, Trait
from app.llm.schemas import StoryLine
from app.pipeline.state import SessionState


@dataclass(frozen=True)
class PlayedEvent:
    event: Event
    result: CheckResult  # an EventResult in a bunker, a plain CheckResult in the final
    lines: list[StoryLine] = field(default_factory=list)


@dataclass(frozen=True)
class Chapter:
    """A bunker, or the final with the survivors of both bunkers."""

    key: str  # "main", "reserve" or "final"
    shelter: str
    characters: list[Character]  # those who are alive at the start
    inventory: list[Trait]  # only for the final; before it, items are cards of the characters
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
                events=[_event(state, "final", state.final_event, state.final)],
                lost=False,
                epilogue=_epilogue(state, "final"),
            )
        )
    return chapters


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
        events=[_event(state, key, by_id[r.event_id], r) for r in result.events],
        lost=result.lost,
        epilogue=_epilogue(state, key),
    )


def _event(state: SessionState, key: str, event: Event, result: CheckResult) -> PlayedEvent:
    written = state.chapters.get(key)
    stories = written.events if written else []
    lines = next((story.lines for story in stories if story.event_id == event.id), [])
    return PlayedEvent(event, result, lines)


def _epilogue(state: SessionState, key: str) -> list[StoryLine]:
    written = state.chapters.get(key)
    return written.epilogue if written else []
