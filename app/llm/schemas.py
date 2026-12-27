"""What each stage sends to the LLM and what it gets back.

The LLM never creates ids: it answers with ids from the data, or by position in a list. Answer
fields have no defaults and no constraints, because the providers require or ignore them.
Docstrings of answer models are sent to the LLM as descriptions.
"""

from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict

NARRATOR = "narrator"

Bunker = Literal["main", "reserve"]
Gender = Literal["male", "female", "unknown"]
TraitKind = Literal["personal", "item"]
RewardKind = Literal["item", "skill"]
Outcome = Literal["critical_success", "success", "failure", "critical_failure"]


def _filled(text: str) -> str:
    text = text.strip()
    if not text:
        raise ValueError("must not be empty")
    return text


# A validator and not a length constraint, so that the JSON schema stays plain.
Text = Annotated[str, AfterValidator(_filled)]


class Answer(BaseModel):
    model_config = ConfigDict(extra="forbid")


# --- Connection test


class PingInput(BaseModel):
    message: str = "ping"


class PingAnswer(Answer):
    ok: bool


# --- Recognition


class ScenarioInput(BaseModel):
    photo_count: int


class ScenarioAnswer(Answer):
    """What the cards say. An empty string means that no such card is readable."""

    catastrophe: str
    shelter: str


class TeamInput(BaseModel):
    team: Bunker
    photo_count: int
    people_count: int | None = None


class TraitAnswer(Answer):
    text: Text
    kind: TraitKind


class CharacterAnswer(Answer):
    name: Text
    gender: Gender
    traits: list[TraitAnswer]


class TeamAnswer(Answer):
    characters: list[CharacterAnswer]


# --- Events


class EventsInput(BaseModel):
    """No characters here, so that events are not tailored to the team."""

    catastrophe: str
    main_shelter: str
    main_event_count: int
    reserve_event_count: int  # 0 when the reserve team is empty
    description_words: int
    wishes: str = ""


class RewardAnswer(Answer):
    text: Text
    kind: RewardKind


class EventAnswer(Answer):
    title: Text
    description: Text
    reward: RewardAnswer


class FinalEventAnswer(Answer):
    title: Text
    description: Text


class EventsAnswer(Answer):
    """reserve_shelter is empty when there are no reserve events."""

    main_events: list[EventAnswer]
    reserve_shelter: str
    reserve_events: list[EventAnswer]
    final_event: FinalEventAnswer


# --- Assessment


class Card(BaseModel):
    """A trait, an item or a possible reward: anything that a modifier can refer to."""

    id: str
    kind: Literal["personal", "item", "skill"]  # "skill" only for a reward
    text: str


class TeamMember(BaseModel):
    id: str
    name: str
    cards: list[Card]


class EventBrief(BaseModel):
    id: str
    title: str
    description: str


class RewardedEvent(EventBrief):
    reward: Card


class AssessmentInput(BaseModel):
    bunker: Bunker
    catastrophe: str
    shelter: str
    characters: list[TeamMember]
    events: list[RewardedEvent]
    modifier_limit: int


class ModifierAnswer(Answer):
    source_id: str
    reason: Text
    value: int


class EventAssessmentAnswer(Answer):
    event_id: str
    participants: list[str]
    modifiers: list[ModifierAnswer]


class AssessmentAnswer(Answer):
    events: list[EventAssessmentAnswer]


class FinalAssessmentInput(BaseModel):
    catastrophe: str
    event: EventBrief
    characters: list[TeamMember]  # survivors of both bunkers
    inventory: list[Card]
    modifier_limit: int


class FinalAssessmentAnswer(Answer):
    modifiers: list[ModifierAnswer]


# --- Stories


class StoryCharacter(BaseModel):
    id: str
    name: str
    gender: Literal["male", "female"]  # decided by the assigned voice when the card is silent
    traits: list[str]


class StoryReason(BaseModel):
    """A card that changed the chance, as the listeners heard it."""

    text: str
    effect: Literal["helps", "harms"]


class StoryEvent(EventBrief):
    outcome: Outcome
    participants: list[str] = []  # character ids; empty means everybody
    reasons: list[StoryReason] = []
    died: str | None = None  # character id
    reward: str | None = None
    reward_holder: str | None = None  # character id


class ChapterInput(BaseModel):
    """One chapter: a bunker, or the final with the survivors of both bunkers."""

    chapter: Literal["main", "reserve", "final"]
    catastrophe: str
    shelter: str
    characters: list[StoryCharacter]
    inventory: list[str] = []  # what the survivors own together; only for the final
    events: list[StoryEvent]  # only those that were played
    bunker_lost: bool = False  # with everybody who is in it
    characters_can_die: bool = True
    earlier_chapters: list[str] = []  # summaries
    write_epilogue: bool  # true for the last chapter of the game
    words_per_event: int
    wishes: str = ""


class StoryLine(Answer):
    """role is "narrator" or a character id."""

    # The short field goes last: a list can stop early after an item that ends with long text.
    text: Text
    role: str


class EventStory(Answer):
    event_id: str
    lines: list[StoryLine]


class ChapterAnswer(Answer):
    """epilogue is empty unless the data asks for it. summary is for the next chapter."""

    events: list[EventStory]
    epilogue: list[StoryLine]
    summary: Text
