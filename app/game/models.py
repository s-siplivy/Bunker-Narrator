"""Data of a game: characters, events, assessments and results.

Everything here is saved as JSON in the session state. Ids are assigned by code, never by the LLM,
and one id is used only once in a game, whatever it belongs to.
"""

from enum import StrEnum

from pydantic import BaseModel


class Gender(StrEnum):
    MALE = "male"
    FEMALE = "female"
    UNKNOWN = "unknown"


class TraitKind(StrEnum):
    PERSONAL = "personal"  # lost when the character dies
    ITEM = "item"  # belongs to the bunker and outlives its owner


class RewardKind(StrEnum):
    ITEM = "item"  # joins the inventory
    SKILL = "skill"  # becomes a personal trait of one character


class Outcome(StrEnum):
    CRITICAL_SUCCESS = "critical_success"
    SUCCESS = "success"
    FAILURE = "failure"
    CRITICAL_FAILURE = "critical_failure"

    @property
    def is_success(self) -> bool:
        return self in (Outcome.CRITICAL_SUCCESS, Outcome.SUCCESS)


class Trait(BaseModel):
    """One card of a character, or something the bunker gained."""

    id: str
    kind: TraitKind
    text: str


class Character(BaseModel):
    id: str
    name: str
    gender: Gender = Gender.UNKNOWN
    traits: list[Trait] = []


class Reward(BaseModel):
    """What a critical success brings. Its id is the source id of its modifiers once it is won."""

    id: str
    kind: RewardKind
    text: str


class Consequence(BaseModel):
    """Lasting harm after a failure. Its id is the source id of its modifiers."""

    id: str
    text: str


class TimeUnit(StrEnum):
    DAY = "day"
    WEEK = "week"
    MONTH = "month"
    YEAR = "year"


# In twelfths of a day, so that twelve months are exactly a year; 52 weeks are a little less.
UNIT_LENGTHS = {
    TimeUnit.DAY: 12,
    TimeUnit.WEEK: 7 * 12,
    TimeUnit.MONTH: 365,
    TimeUnit.YEAR: 365 * 12,
}


class EventTime(BaseModel):
    """When an event happens, counted from 1: the third month in the bunker is 3 and MONTH."""

    amount: int
    unit: TimeUnit

    def is_after(self, other: "EventTime") -> bool:
        """Whether this day, week, month or year ends later than the other one.

        They may overlap: week 3 is after day 18, because the event can be at the end of the week.
        """
        return self.amount * UNIT_LENGTHS[self.unit] > other.amount * UNIT_LENGTHS[other.unit]


class Event(BaseModel):
    """One event. The final event has no reward and no consequence."""

    id: str
    title: str
    description: str
    time: EventTime | None = None
    reward: Reward | None = None
    consequence: Consequence | None = None


class Modifier(BaseModel):
    """Effect of one source on the chance of an event: a trait, a won reward or a consequence."""

    source_id: str
    value: int
    reason: str


class EventAssessment(BaseModel):
    """What the LLM thinks about one event. Untrusted: the rules ignore what does not fit."""

    event_id: str
    participants: list[str] = []  # character ids
    modifiers: list[Modifier] = []


class BunkerSetup(BaseModel):
    """Everything needed to simulate one bunker."""

    characters: list[Character] = []
    events: list[Event] = []
    assessments: list[EventAssessment] = []


class CheckResult(BaseModel):
    """One roll and how its chance came together."""

    base_chance: int
    modifiers: list[Modifier]  # only those that counted, each already clamped
    modifiers_total: int  # clamped, so it can differ from the sum of the list
    chance: int
    roll: int
    outcome: Outcome


class EventResult(CheckResult):
    event_id: str
    participants: list[str]  # ids of those who were alive before the roll
    lives_left: int
    died: str | None = None  # character id
    reward: Reward | None = None  # only when it was won
    reward_holder: str | None = None  # character id, only for a skill
    consequence: Consequence | None = None  # only when it happened


class BunkerResult(BaseModel):
    """Course and end of one bunker. Skipped events have no result.

    Survivors keep only their personal traits, won skills included; every item is in the inventory.
    All three lists are empty when the bunker is lost.
    """

    events: list[EventResult]
    lives_left: int
    lost: bool
    survivors: list[Character]
    inventory: list[Trait]
    consequences: list[Consequence] = []


class SimulationResult(BaseModel):
    """Both bunkers before the final. No reserve result means that its team was empty."""

    main: BunkerResult
    reserve: BunkerResult | None = None

    @property
    def surviving_bunkers(self) -> list[BunkerResult]:
        """The bunkers that take part in the final. Empty means that the game is lost."""
        return [b for b in (self.main, self.reserve) if b is not None and not b.lost]
