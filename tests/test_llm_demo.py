"""The demo provider serves every stage. The checks of the stages run on its answers too."""

import pytest

from app.core import db
from app.core.config import load_config
from app.llm import stages
from app.llm.demo import DemoProvider
from app.llm.schemas import (
    AssessmentInput,
    Card,
    ChapterInput,
    EventBrief,
    EventsInput,
    FinalAssessmentInput,
    RatedEvent,
    StoryCharacter,
    StoryEvent,
    TeamInput,
    TeamMember,
)

DEMO = DemoProvider()
OUTCOMES = ("critical_success", "success", "failure", "critical_failure")


def test_descriptions_have_the_length_asked_for() -> None:
    def words(limit: int) -> int:
        data = EventsInput(
            catastrophe="",
            main_shelter="",
            main_event_count=7,
            reserve_event_count=7,
            description_words=limit,
        )
        answer = stages.invent_events(DEMO, data, "neutral")
        events = [*answer.main_events, *answer.reserve_events, answer.final_event]
        return sum(len(event.description.split()) for event in events)

    assert words(12) < words(25) < words(45)


@pytest.mark.parametrize(("event_count", "people_count"), [(1, 1), (5, None), (20, 11)])
def test_every_stage(event_count: int, people_count: int | None) -> None:
    path = load_config().db_path
    db.init_db(path)
    scenario = stages.recognize_scenario(DEMO, path, [b"photo"])
    team = stages.recognize_team(
        DEMO, path, [b"photo"], TeamInput(team="main", photo_count=1, people_count=people_count)
    )
    assert len(team.characters) == (people_count or 4)
    assert len({c.name for c in team.characters}) == len(team.characters)

    invented = stages.invent_events(
        DEMO,
        EventsInput(
            catastrophe=scenario.catastrophe,
            main_shelter=scenario.shelter,
            main_event_count=event_count,
            reserve_event_count=event_count,
            description_words=30,
        ),
        "neutral",
    )
    members = [
        TeamMember(
            id=f"c{i}",
            name=c.name,
            cards=[Card(id=f"c{i}t{j}", kind=t.kind, text=t.text) for j, t in enumerate(c.traits)],
        )
        for i, c in enumerate(team.characters)
    ]
    events = [
        RatedEvent(
            id=f"e{i}",
            title=e.title,
            description=e.description,
            reward=Card(id=f"r{i}", kind=e.reward.kind, text=e.reward.text),
            consequence=Card(id=f"x{i}", kind="damage", text=e.consequence),
        )
        for i, e in enumerate(invented.main_events)
    ]
    assessment = stages.assess_events(
        DEMO,
        AssessmentInput(
            bunker="main",
            catastrophe=scenario.catastrophe,
            shelter=scenario.shelter,
            characters=members,
            events=events,
            modifier_limit=5,
            ignored_effect=3,
        ),
    )
    assert all(3 < abs(m.value) <= 5 for e in assessment.events for m in e.modifiers)

    final = invented.final_event
    final_event = EventBrief(id="f", title=final.title, description=final.description)
    assert stages.assess_final(
        DEMO,
        FinalAssessmentInput(
            catastrophe=scenario.catastrophe,
            event=final_event,
            characters=members,
            inventory=[Card(id="r0", kind="item", text="насос")],
            modifier_limit=15,
            ignored_effect=3,
        ),
    ).modifiers

    story = [
        StoryEvent(
            **event.model_dump(exclude={"reward", "consequence"}),
            outcome=OUTCOMES[i % 4],
            participants=assessment.events[i].participants,
            died="c0" if i == 3 else None,
            reward=event.reward.text if i % 4 == 0 else None,
            consequence=event.consequence.text if i % 4 > 1 else None,
        )
        for i, event in enumerate(events)
    ]
    chapter = stages.write_chapter(
        DEMO,
        ChapterInput(
            chapter="main",
            catastrophe=scenario.catastrophe,
            shelter=scenario.shelter,
            characters=[
                StoryCharacter(id=m.id, name=m.name, gender="female", traits=[]) for m in members
            ],
            events=story,
            bunker_lost=True,
            write_epilogue=True,
            words_per_event=60,
            introduction_words=60,
        ),
        "neutral",
    )
    lines = [line for event in chapter.events for line in event.lines]
    assert not any("{" in line.text for line in lines)
    # What a failure has left is heard before the next event.
    assert all(
        chapter.events[i].introduction != event.description
        for i, event in enumerate(events)
        if i % 4 == 3 or i % 4 == 0 and i
    )
    assert "c0" not in {line.role for event in chapter.events[4:] for line in event.lines}
