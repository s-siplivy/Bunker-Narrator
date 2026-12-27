"""The LLM stages of a game, one function each. All of them raise LlmError.

Recognition is cached. Creative stages are not, otherwise every game would get the same events;
the caller stores their results.

repeats_instructions tells that the same stage runs several times in a game, once for each team or
chapter, so the provider should keep its instructions in the prompt cache.
"""

from collections.abc import Callable, Iterable
from pathlib import Path
from string import Template

from app.llm.cache import ask_cached
from app.llm.provider import Provider, Request, ask
from app.llm.schemas import (
    NARRATOR,
    AssessmentAnswer,
    AssessmentInput,
    ChapterAnswer,
    ChapterInput,
    EventsAnswer,
    EventsInput,
    FinalAssessmentAnswer,
    FinalAssessmentInput,
    PingAnswer,
    PingInput,
    ScenarioAnswer,
    ScenarioInput,
    StoryLine,
    TeamAnswer,
    TeamInput,
)
from app.llm.tones import TONES

PROMPTS_DIR = Path(__file__).parent / "prompts"


def check_connection(provider: Provider) -> None:
    """Make one tiny request: it proves the key, the model and structured answers."""
    ask(provider, Request("Connection test. Set ok to true.", PingInput(), PingAnswer))


def recognize_scenario(
    provider: Provider, db_path: Path, photos: list[bytes], refresh: bool = False
) -> ScenarioAnswer:
    """Read the catastrophe and the shelter from JPEG photos. refresh ignores the cached answer."""

    def is_useful(answer: ScenarioAnswer) -> bool:
        return bool(answer.catastrophe.strip() or answer.shelter.strip())

    data = ScenarioInput(photo_count=len(photos))
    request = Request(_prompt("recognize_scenario"), data, ScenarioAnswer, tuple(photos))
    return ask_cached(db_path, provider, request, is_useful, refresh)


def recognize_team(
    provider: Provider,
    db_path: Path,
    photos: list[bytes],
    data: TeamInput,
    refresh: bool = False,
    repeats_instructions: bool = False,
) -> TeamAnswer:
    """Read the characters of one team from JPEG photos. refresh ignores the cached answer."""
    request = Request(
        _prompt("recognize_team"),
        data,
        TeamAnswer,
        tuple(photos),
        repeats_instructions=repeats_instructions,
    )
    return ask_cached(db_path, provider, request, lambda a: bool(a.characters), refresh)


def invent_events(
    provider: Provider,
    data: EventsInput,
    tone: str,
    admin_instructions: str = "",
    check_times: Callable[[EventsAnswer], None] | None = None,
) -> EventsAnswer:
    """Invent the events of both bunkers and the final event.

    check_times raises ValueError when the events are not in the order of time; the rules of time
    belong to the game, so the caller brings them.
    """

    def check(answer: EventsAnswer) -> None:
        for name, expected, events in (
            ("main_events", data.main_event_count, answer.main_events),
            ("reserve_events", data.reserve_event_count, answer.reserve_events),
        ):
            if len(events) != expected:
                raise ValueError(f"{name} must have exactly {expected} events, not {len(events)}")
        if data.reserve_event_count and not answer.reserve_shelter.strip():
            raise ValueError("reserve_shelter must not be empty")
        if check_times:
            check_times(answer)

    instructions = _prompt("events", tone, admin_instructions)
    return ask(provider, Request(instructions, data, EventsAnswer, check=check))


def assess_events(
    provider: Provider,
    data: AssessmentInput,
    admin_instructions: str = "",
    repeats_instructions: bool = False,
) -> AssessmentAnswer:
    """Judge how the cards of one team affect each of its events."""
    characters = {c.id for c in data.characters}
    sources = {card.id for c in data.characters for card in c.cards}
    sources |= {event.reward.id for event in data.events}
    sources |= {event.consequence.id for event in data.events if event.consequence}

    def check(answer: AssessmentAnswer) -> None:
        _require_same_events(data.events, answer.events)
        for event in answer.events:
            if not event.participants:
                raise ValueError(f"event {event.event_id} has no participants")
            _require_known("participant", event.participants, characters, "the id of a character")
            _require_known(
                "source_id",
                (m.source_id for m in event.modifiers),
                sources,
                "the id of a card, a reward or a consequence, not of a character or an event",
            )

    instructions = _prompt("assessment", admin_instructions=admin_instructions)
    request = Request(
        instructions,
        data,
        AssessmentAnswer,
        check=check,
        repeats_instructions=repeats_instructions,
    )
    return ask(provider, request)


def assess_final(
    provider: Provider, data: FinalAssessmentInput, admin_instructions: str = ""
) -> FinalAssessmentAnswer:
    """Judge how everything that is left affects the final event."""
    sources = {card.id for c in data.characters for card in c.cards}
    sources |= {card.id for card in [*data.inventory, *data.consequences]}

    def check(answer: FinalAssessmentAnswer) -> None:
        _require_known(
            "source_id",
            (m.source_id for m in answer.modifiers),
            sources,
            "the id of a card or of an entry of inventory or consequences, not of a character",
        )

    instructions = _prompt("final_assessment", admin_instructions=admin_instructions)
    return ask(provider, Request(instructions, data, FinalAssessmentAnswer, check=check))


def write_chapter(
    provider: Provider,
    data: ChapterInput,
    tone: str,
    admin_instructions: str = "",
    repeats_instructions: bool = False,
) -> ChapterAnswer:
    """Write the story of one bunker or of the final."""
    roles = {NARRATOR} | {c.id for c in data.characters}

    def check(answer: ChapterAnswer) -> None:
        _require_same_events(data.events, answer.events)
        dead: set[str] = set()
        for event, story in zip(data.events, answer.events, strict=True):
            _require_speakers(f"event {event.id}", story.lines, roles, dead)
            if event.died:  # after the check: the last words are fine
                dead.add(event.died)
        if data.bunker_lost:
            dead = roles - {NARRATOR}
        _require_speakers("epilogue", answer.epilogue, roles, dead)
        parts = {f"event {story.event_id}": story.lines for story in answer.events}
        if data.write_epilogue:
            parts["epilogue"] = answer.epilogue
        silent = [where for where, lines in parts.items() if not _until_narrator(lines)]
        if silent:
            raise ValueError(f'no line of the "{NARRATOR}" in: {", ".join(silent)}')

    instructions = _prompt("stories", tone, admin_instructions)
    request = Request(
        instructions,
        data,
        ChapterAnswer,
        check=check,
        repeats_instructions=repeats_instructions,
    )
    answer = ask(provider, request)
    for story in answer.events:
        story.lines = _until_narrator(story.lines)
    answer.epilogue = _until_narrator(answer.epilogue)
    return answer


def _until_narrator(lines: list[StoryLine]) -> list[StoryLine]:
    """Drop the lines of characters at the end: the narrator has the last word."""
    last = max((n for n, line in enumerate(lines, 1) if line.role == NARRATOR), default=0)
    return lines[:last]


def _prompt(name: str, tone: str | None = None, admin_instructions: str = "") -> str:
    """Load the prompt of a stage. Placeholders bring in the parts that stages share."""
    admin = admin_instructions.strip()
    values = {
        "player_data": _read("shared_player_data"),
        "speech": _read("shared_speech"),
        "tone": TONES[tone].instruction if tone else "",
        "admin_instructions": f"## Additional instructions from the owner\n\n{admin}"
        if admin
        else "",
    }
    return Template(_read(name)).substitute(values).strip()


def _read(name: str) -> str:
    return (PROMPTS_DIR / f"{name}.md").read_text(encoding="utf-8").strip()


def _require_same_events(asked: Iterable, answered: Iterable) -> None:
    expected = [event.id for event in asked]
    actual = [event.event_id for event in answered]
    if actual != expected:
        raise ValueError(f"events must have exactly these event_id values in order: {expected}")


def _require_speakers(where: str, lines: list[StoryLine], roles: set[str], dead: set[str]) -> None:
    speakers = {line.role for line in lines}
    _require_known("role", speakers, roles, f'"{NARRATOR}" or the id of a character')
    if speakers & dead:
        raise ValueError(f"{where}: {sorted(speakers & dead)} are gone by then and cannot speak")


def _require_known(what: str, values: Iterable[str], known: set[str], allowed: str) -> None:
    unknown = sorted(set(values) - known)
    if unknown:
        raise ValueError(f"unknown {what}: {unknown[:5]}; it must be {allowed}")
