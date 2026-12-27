"""Stages 4 to 9: from the confirmed cards to the written story and its MP3.

A stage changes the state only when it has succeeded. The worker saves the state after each one, so
a retry goes on with the stage that failed and finds the rolls of the earlier ones in place.
"""

import secrets
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from itertools import pairwise, takewhile
from pathlib import Path
from random import Random

from app.game import rules
from app.game.models import (
    BunkerSetup,
    Character,
    Consequence,
    Event,
    EventAssessment,
    EventResult,
    EventTime,
    Modifier,
    Reward,
    RewardKind,
    Trait,
)
from app.game.settings import IGNORED_EFFECT
from app.llm import stages
from app.llm.provider import Provider
from app.llm.schemas import (
    AssessmentInput,
    Bunker,
    Card,
    ChapterInput,
    EventAnswer,
    EventBrief,
    EventsAnswer,
    EventsInput,
    FinalAssessmentInput,
    FinalEventAnswer,
    RatedEvent,
    StoryCharacter,
    StoryEvent,
    StoryReason,
    TeamMember,
)
from app.pipeline.chapters import (
    Chapter,
    PlayedEvent,
    describe_time,
    named_modifiers,
    played_chapters,
)
from app.pipeline.lengths import LENGTHS, MIN_EVENT_WORDS
from app.pipeline.settings import Instructions
from app.pipeline.state import SessionState
from app.pipeline.track import build_track
from app.speech.recording import record
from app.speech.silero import open_silero
from app.speech.voices import assign_voices

AUDIO_STAGE = "audio"
RECORDINGS = "story*.mp3"  # pattern of the file names
MAX_TIME = 999  # of any unit; more would only be a mistake


@dataclass(frozen=True)
class Tools:
    """What the stages need besides the state."""

    provider: Callable[[], Provider]  # created on demand: a missing key fails only an LLM stage
    instructions: Instructions  # from the admin
    own_stress: Mapping[str, str]  # from the admin, see speech.stress
    rng: Random
    directory: Path  # files of the session
    models_dir: Path
    report: Callable[[str], None]  # details for the progress page


@dataclass(frozen=True)
class Stage:
    name: str
    label: str  # for the progress page
    run: Callable[[SessionState, Tools], None]
    applies: Callable[[SessionState], bool] = lambda state: True
    # The only field of the state that run changes. Set for neighbouring stages that do not need
    # each other's result, so that they can run at the same time.
    result: str = ""


def next_stage(state: SessionState) -> Stage | None:
    """Return the first stage that is not finished; None when the game is complete."""
    return next(iter(next_stages(state)), None)


def next_stages(state: SessionState) -> list[Stage]:
    """Return the first unfinished stage and those that can run at the same time."""
    unfinished = [s for s in planned_stages(state) if s.name not in state.completed]
    return list(takewhile(lambda stage: stage.result, unfinished)) or unfinished[:1]


def is_story_unfinished(state: SessionState) -> bool:
    """Whether the story options still change anything; the audio stage does not use them."""
    stage = next_stage(state)
    return stage is not None and stage.name != AUDIO_STAGE


def voice_again(state: SessionState) -> None:
    """Prepare a finished game for a new recording. Stages that are newer than the game stay out."""
    state.completed = [s.name for s in planned_stages(state) if s.name != AUDIO_STAGE]
    state.error = ""


def planned_stages(state: SessionState) -> list[Stage]:
    """List the stages of this game, as far as it is known already."""
    return [stage for stage in STAGES if stage.applies(state)]


# --- Events


def _invent_events(state: SessionState, tools: Tools) -> None:
    count = state.settings.events_per_bunker
    answer = stages.invent_events(
        tools.provider(),
        EventsInput(
            catastrophe=state.catastrophe,
            main_shelter=state.shelter,
            main_event_count=count,
            reserve_event_count=count if _has_reserve(state) else 0,
            description_words=LENGTHS[state.length].description_words,
            wishes=state.wishes,
        ),
        state.tone,
        tools.instructions.events,
        _check_times,
    )
    state.main_events = _events("m", answer.main_events)
    state.reserve_shelter = answer.reserve_shelter
    state.reserve_events = _events("r", answer.reserve_events)
    state.final_event = Event(
        id="final",
        title=answer.final_event.title,
        description=answer.final_event.description,
        time=_time(answer.final_event),
    )


def _check_times(answer: EventsAnswer) -> None:
    """Raise ValueError with everything that is wrong with the times of the events."""
    main = [(f"main_events, event {n}", e) for n, e in enumerate(answer.main_events, 1)]
    reserve = [(f"reserve_events, event {n}", e) for n, e in enumerate(answer.reserve_events, 1)]
    final = ("final_event", answer.final_event)
    problems = [
        f"{where}: the amount of time must be from 1 to {MAX_TIME}"
        for where, event in [*main, *reserve, final]
        if not 1 <= event.time.amount <= MAX_TIME
    ]
    problems += [
        f"{where}: {later.time.unit} {later.time.amount} is not later than"
        f" {earlier.time.unit} {earlier.time.amount} of {before}"
        for events in (main, reserve)
        for (before, earlier), (where, later) in pairwise([*events, final])
        if not _time(later).is_after(_time(earlier))
    ]
    if problems:
        raise ValueError("\n".join(problems))


def _time(answer: EventAnswer | FinalEventAnswer) -> EventTime:
    return EventTime.model_validate(answer.time.model_dump())


def _events(prefix: str, answers: list[EventAnswer]) -> list[Event]:
    return [
        Event(
            id=f"{prefix}e{number}",
            title=answer.title,
            description=answer.description,
            time=_time(answer),
            reward=Reward(
                id=f"{prefix}e{number}r",
                kind=RewardKind(answer.reward.kind),
                text=answer.reward.text,
            ),
            consequence=Consequence(id=f"{prefix}e{number}c", text=answer.consequence),
        )
        for number, answer in enumerate(answers, 1)
    ]


# --- Assessment


def _assess_main(state: SessionState, tools: Tools) -> None:
    state.main_assessments = _assess(
        state, tools, "main", state.shelter, state.main.characters, state.main_events
    )


def _assess_reserve(state: SessionState, tools: Tools) -> None:
    state.reserve_assessments = _assess(
        state,
        tools,
        "reserve",
        state.reserve_shelter,
        state.reserve.characters,
        state.reserve_events,
    )


def _assess(
    state: SessionState,
    tools: Tools,
    bunker: Bunker,
    shelter: str,
    characters: list[Character],
    events: list[Event],
) -> list[EventAssessment]:
    data = AssessmentInput(
        bunker=bunker,
        catastrophe=state.catastrophe,
        shelter=shelter,
        characters=[_member(c) for c in characters],
        events=[
            RatedEvent(
                **dict(_brief(e)),
                reward=_card(e.reward),
                consequence=_damage(e.consequence) if e.consequence else None,
            )
            for e in events
            if e.reward
        ],
        modifier_limit=state.settings.modifier_limit,
        ignored_effect=IGNORED_EFFECT,
    )
    answer = stages.assess_events(tools.provider(), data, tools.instructions.assessment)
    return [EventAssessment.model_validate(e.model_dump()) for e in answer.events]


def _member(character: Character) -> TeamMember:
    return TeamMember(
        id=character.id, name=character.name, cards=[_card(t) for t in character.traits]
    )


def _card(source: Trait | Reward) -> Card:
    return Card(id=source.id, kind=source.kind.value, text=source.text)


def _damage(consequence: Consequence) -> Card:
    return Card(id=consequence.id, kind="damage", text=consequence.text)


def _brief(event: Event) -> EventBrief:
    return EventBrief(
        id=event.id,
        time=describe_time(event.time),
        title=event.title,
        description=event.description,
    )


# --- Dice


def _simulate(state: SessionState, tools: Tools) -> None:
    state.simulation = rules.simulate_bunkers(
        BunkerSetup(
            characters=state.main.characters,
            events=state.main_events,
            assessments=state.main_assessments,
        ),
        BunkerSetup(
            characters=state.reserve.characters,
            events=state.reserve_events,
            assessments=state.reserve_assessments,
        ),
        state.settings,
        tools.rng,
    )


def _play_final(state: SessionState, tools: Tools) -> None:
    assert state.simulation and state.final_event
    bunkers = state.simulation.surviving_bunkers
    answer = stages.assess_final(
        tools.provider(),
        FinalAssessmentInput(
            catastrophe=state.catastrophe,
            event=_brief(state.final_event),
            characters=[_member(c) for b in bunkers for c in b.survivors],
            inventory=[_card(item) for b in bunkers for item in b.inventory],
            consequences=[_damage(harm) for b in bunkers for harm in b.consequences],
            modifier_limit=state.settings.modifier_limit,
            ignored_effect=IGNORED_EFFECT,
        ),
        tools.instructions.assessment,
    )
    modifiers = [Modifier.model_validate(m.model_dump()) for m in answer.modifiers]
    state.final = rules.play_final(state.simulation, modifiers, state.settings, tools.rng)


# --- Stories


def _assign_voices(state: SessionState, tools: Tools) -> None:
    teams = (state.main.characters, state.reserve.characters)
    state.voices = assign_voices([{c.id: c.gender.value for c in team} for team in teams])


def _story_stage(key: str, label: str, applies: Callable[[SessionState], bool]) -> Stage:
    def run(state: SessionState, tools: Tools) -> None:
        chapters = played_chapters(state)
        chapter = next(c for c in chapters if c.key == key)
        earlier = [state.chapters[c.key].summary for c in chapters[: chapters.index(chapter)]]
        data = ChapterInput(
            chapter=chapter.key,
            catastrophe=state.catastrophe,
            shelter=chapter.shelter,
            characters=[_story_character(state, c) for c in chapter.characters],
            inventory=[item.text for item in chapter.inventory],
            consequences=[harm.text for harm in chapter.consequences],
            events=[_story_event(e, state.length) for e in chapter.events],
            bunker_lost=chapter.lost,
            characters_can_die=state.settings.characters_can_die,
            earlier_chapters=earlier,
            write_epilogue=chapter is chapters[-1],
            words_per_event=_words_per_event(state, chapters),
            introduction_words=LENGTHS[state.length].introduction_words,
            wishes=state.wishes,
        )
        state.chapters[key] = stages.write_chapter(
            tools.provider(), data, state.tone, tools.instructions.stories, len(chapters) > 1
        )

    return Stage(f"story_{key}", label, run, applies)


def _story_character(state: SessionState, character: Character) -> StoryCharacter:
    return StoryCharacter(
        id=character.id,
        name=character.name,
        # Known genders have a voice of the same gender, unknown ones take that of the voice.
        gender=state.voices[character.id].gender,
        traits=[t.text for t in character.traits],
    )


def _story_event(played: PlayedEvent, length: str) -> StoryEvent:
    result = played.result
    helps, harms, _ = named_modifiers(result, LENGTHS[length].named_cards)
    story = StoryEvent(
        **dict(_brief(played.event)),
        outcome=result.outcome.value,
        reasons=[
            StoryReason(text=m.reason, effect="helps" if m.value > 0 else "harms")
            for m in helps + harms
        ],
    )
    if isinstance(result, EventResult):
        story.participants = result.participants
        story.died = result.died
        story.reward = result.reward.text if result.reward else None
        story.reward_holder = result.reward_holder
        story.consequence = result.consequence.text if result.consequence else None
    return story


def _words_per_event(state: SessionState, chapters: list[Chapter]) -> int:
    count = sum(len(chapter.events) for chapter in chapters)
    length = LENGTHS[state.length]
    return max(MIN_EVENT_WORDS, min(length.max_event_words, length.story_words // count))


# --- Audio


def _record_track(state: SessionState, tools: Tools) -> None:
    # The same name for every attempt, so that an attempt that was killed leaves nothing behind.
    part = tools.directory / "story.mp3.part"
    tools.report("готовлю голос")  # the first time this can mean a long download
    try:
        with open_silero(tools.models_dir) as say:
            record(
                build_track(state),
                say,
                part,
                lambda done, total: tools.report(f"{done} из {total}"),
                tools.own_stress,
            )
        # A new name: Windows does not replace a file that is being played, and no browser can mix
        # up two recordings. The worker deletes the old one.
        name = f"story-{secrets.token_hex(4)}.mp3"
        part.replace(tools.directory / name)
    finally:
        part.unlink(missing_ok=True)
    state.previous_audio_file, state.audio_file = state.audio_file, name


def _has_reserve(state: SessionState) -> bool:
    return bool(state.reserve.characters)


def _may_have_final(state: SessionState) -> bool:
    return state.simulation is None or bool(state.simulation.surviving_bunkers)


STAGES = (
    Stage("events", "Придумываю события", _invent_events),
    Stage(
        "assessment_main",
        "Оцениваю основную команду",
        _assess_main,
        result="main_assessments",
    ),
    Stage(
        "assessment_reserve",
        "Оцениваю резервную команду",
        _assess_reserve,
        _has_reserve,
        result="reserve_assessments",
    ),
    Stage("simulation", "Бросаю кубик", _simulate),
    Stage("final", "Разыгрываю финал", _play_final, _may_have_final),
    Stage("voices", "Раздаю голоса", _assign_voices),
    _story_stage("main", "Пишу историю основного бункера", lambda state: True),
    _story_stage("reserve", "Пишу историю резервного бункера", _has_reserve),
    _story_stage("final", "Пишу финал", _may_have_final),
    Stage(AUDIO_STAGE, "Озвучиваю историю", _record_track),
)
