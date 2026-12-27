"""What each stage sends to the LLM and what it gets back.

The LLM never creates ids: it answers with ids from the data, or by position in a list. Answer
fields have no defaults and no constraints, because the providers require or ignore them.
Docstrings of answer models are sent to the LLM as descriptions.
"""

from typing import Annotated, Any, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, model_validator

NARRATOR = "narrator"

Bunker = Literal["main", "reserve"]
Gender = Literal["male", "female", "unknown"]
TraitKind = Literal["personal", "item"]
RewardKind = Literal["item", "skill"]
TimeUnit = Literal["day", "week", "month", "year"]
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


class TimeAnswer(Answer):
    """Counted from 1: amount 3 and unit "month" mean the third month in the bunker."""

    amount: int
    unit: TimeUnit


class EventAnswer(Answer):
    time: TimeAnswer
    title: Text
    description: Text
    reward: RewardAnswer
    consequence: Text


class FinalEventAnswer(Answer):
    time: TimeAnswer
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
    """Anything that a modifier can refer to: a trait, an item, a reward or a consequence."""

    id: str
    # "skill" is only for a reward, "damage" only for a consequence.
    kind: Literal["personal", "item", "skill", "damage"]
    text: str


class TeamMember(BaseModel):
    id: str
    name: str
    cards: list[Card]


class EventBrief(BaseModel):
    id: str
    time: str = ""  # in Russian words; empty in games of an older version
    title: str
    description: str


class RatedEvent(EventBrief):
    """An event with what it can leave behind."""

    reward: Card
    consequence: Card | None = None  # missing in games of an older version


class AssessmentInput(BaseModel):
    bunker: Bunker
    catastrophe: str
    shelter: str
    characters: list[TeamMember]
    events: list[RatedEvent]
    modifier_limit: int
    ignored_effect: int  # an effect of this size or smaller does not count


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
    consequences: list[Card] = []  # what the failures have left
    modifier_limit: int
    ignored_effect: int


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
    consequence: str | None = None  # only when it happened


class ChapterInput(BaseModel):
    """One chapter: a bunker, or the final with the survivors of both bunkers."""

    chapter: Literal["main", "reserve", "final"]
    catastrophe: str
    shelter: str
    characters: list[StoryCharacter]
    # What the survivors own together and what still harms them; only for the final.
    inventory: list[str] = []
    consequences: list[str] = []
    events: list[StoryEvent]  # only those that were played
    bunker_lost: bool = False  # with everybody who is in it
    characters_can_die: bool = True
    earlier_chapters: list[str] = []  # summaries
    write_epilogue: bool  # true for the last chapter of the game
    words_per_event: int
    introduction_words: int
    wishes: str = ""


class StoryLine(Answer):
    """role is "narrator" or a character id."""

    # The short field goes last: a list can stop early after an item that ends with long text.
    text: Text
    role: str


class EventStory(Answer):
    """introduction is heard before the roll, lines after it."""

    event_id: str
    introduction: str
    lines: list[StoryLine]

    @model_validator(mode="before")
    @classmethod
    def _accept_older_games(cls, data: Any) -> Any:
        """Saved stories may have no introduction. A default would make the field optional."""
        return {"introduction": ""} | data if isinstance(data, dict) else data


class ChapterAnswer(Answer):
    """epilogue is empty unless the data asks for it. summary is for the next chapter."""

    events: list[EventStory]
    epilogue: list[StoryLine]
    summary: Text
