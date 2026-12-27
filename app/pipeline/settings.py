"""Stored settings of the pipeline that the admin edits."""

from pydantic import BaseModel

from app.game.settings import GameSettings
from app.pipeline.lengths import DEFAULT_LENGTH

NEW_GAME_SECTION = "new_game"
INSTRUCTIONS_SECTION = "instructions"


class NewGameDefaults(BaseModel):
    """What the form of a new game starts with. Every session keeps its own copy."""

    length: str = DEFAULT_LENGTH
    settings: GameSettings = GameSettings()


class Instructions(BaseModel):
    """Additions to the prompts. Every stage reads them when it starts, like the LLM settings."""

    events: str = ""
    assessment: str = ""  # also for the final assessment
    stories: str = ""
