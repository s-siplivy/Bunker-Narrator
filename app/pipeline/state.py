"""Everything a game session knows, saved as JSON after every stage."""

from enum import StrEnum

from pydantic import BaseModel

from app.core.sessions import Session
from app.game.models import (
    Character,
    CheckResult,
    Event,
    EventAssessment,
    Gender,
    SimulationResult,
    Trait,
    TraitKind,
)
from app.game.settings import GameSettings
from app.llm.schemas import ChapterAnswer
from app.llm.tones import DEFAULT_TONE
from app.pipeline.lengths import DEFAULT_LENGTH
from app.speech.voices import Voice


class Zone(StrEnum):
    """A group of photos that is recognised by one request."""

    SCENARIO = "scenario"
    MAIN = "main"
    RESERVE = "reserve"


class ZonePhotos(BaseModel):
    """Photos of a zone and how their recognition goes."""

    files: list[str] = []  # names in the directory of the session
    pending: bool = False  # waits for recognition
    refresh: bool = False  # recognise without the cache
    error: str = ""


class Team(BaseModel):
    people_count: int | None = None
    characters: list[Character] = []


class SessionState(BaseModel):
    """The input of a game and the results of its stages. New fields need a default."""

    tone: str = DEFAULT_TONE
    length: str = DEFAULT_LENGTH
    wishes: str = ""
    settings: GameSettings = GameSettings()
    photos: dict[Zone, ZonePhotos] = {zone: ZonePhotos() for zone in Zone}

    catastrophe: str = ""
    shelter: str = ""
    main: Team = Team()
    reserve: Team = Team()

    completed: list[str] = []  # names of the finished generation stages
    error: str = ""  # why the last generation or recording failed, safe to show

    main_events: list[Event] = []
    reserve_shelter: str = ""
    reserve_events: list[Event] = []
    final_event: Event | None = None
    main_assessments: list[EventAssessment] = []
    reserve_assessments: list[EventAssessment] = []
    simulation: SimulationResult | None = None
    final: CheckResult | None = None
    voices: dict[str, Voice] = {}  # by character id
    chapters: dict[str, ChapterAnswer] = {}  # "main", "reserve" and "final"
    audio_file: str = ""  # name in the directory of the session; every recording has its own
    # Somebody may still be listening to it, so it is kept until the next recording.
    previous_audio_file: str = ""

    def team(self, zone: Zone) -> Team:
        """Return the team of a zone."""
        return {Zone.MAIN: self.main, Zone.RESERVE: self.reserve}[zone]

    @property
    def can_return_to_review(self) -> bool:
        """Once the dice are rolled, new cards would mean a new roll."""
        return self.simulation is None

    def return_to_review(self) -> None:
        """Forget what was generated, so that the cards can be edited again."""
        if not self.can_return_to_review:
            raise ValueError("the dice are already rolled")
        self.completed = []
        self.error = ""
        self.main_events = self.reserve_events = []
        self.main_assessments = self.reserve_assessments = []
        self.reserve_shelter = ""
        self.final_event = None


def load_state(session: Session) -> SessionState:
    """Read the state of a stored session."""
    return SessionState.model_validate_json(session.state)


def make_characters(
    zone: Zone, people: list[tuple[str, Gender, list[tuple[str, TraitKind]]]]
) -> list[Character]:
    """Build characters from (name, gender, [(text, kind)]) with ids that are unique in the game."""
    prefix = {Zone.MAIN: "m", Zone.RESERVE: "r"}[zone]
    return [
        Character(
            id=f"{prefix}{number}",
            name=name,
            gender=gender,
            traits=[
                Trait(id=f"{prefix}{number}t{index}", kind=kind, text=text)
                for index, (text, kind) in enumerate(traits, 1)
            ],
        )
        for number, (name, gender, traits) in enumerate(people, 1)
    ]
