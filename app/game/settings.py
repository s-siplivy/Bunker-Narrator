"""Settings of the game rules with their defaults."""

from typing import Annotated, Self

from pydantic import BaseModel, Field, model_validator

# A card that changes a chance by this many points or fewer does not count.
IGNORED_EFFECT = 3

Chance = Annotated[int, Field(ge=0, le=100)]


class GameSettings(BaseModel):
    """Numbers of one game. All chances are percent, rolls are D100.

    The defaults go together. Simulated with teams of 4 to 6 people with 5 to 7 cards, the main
    bunker survives in about 86% of the games with a strong team, 67% with an average one and 37%
    with a weak one; the reserve bunker in 66%, 43% and 18%. This expects that the cards of an
    average team add about 10 points per event, which is what the assessment prompts ask for.
    """

    events_per_bunker: int = Field(default=5, ge=1, le=20)
    lives_per_bunker: int = Field(default=3, ge=1, le=20)
    main_base_chance: Chance = 50
    reserve_base_chance: Chance = 35
    final_base_chance: Chance = 45
    # Both limits work in both directions: 25 means -25 to +25.
    modifier_limit: Chance = 25
    modifiers_total_limit: Chance = 45
    lowest_chance: Chance = 5
    highest_chance: Chance = 95
    # 0 and 101 switch the critical results off.
    critical_success_max: int = Field(default=5, ge=0, le=100)
    critical_failure_min: int = Field(default=96, ge=1, le=101)
    characters_can_die: bool = True

    @model_validator(mode="after")
    def _check_limits(self) -> Self:
        """A critical success must also be a success, a critical failure also a failure."""
        if self.lowest_chance > self.highest_chance:
            raise ValueError("lowest_chance must not be above highest_chance")
        if self.lowest_chance < self.critical_success_max:
            raise ValueError("lowest_chance must not be below critical_success_max")
        if self.highest_chance >= self.critical_failure_min:
            raise ValueError("highest_chance must be below critical_failure_min")
        return self
