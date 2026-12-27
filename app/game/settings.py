"""Settings of the game rules with their defaults."""

from typing import Annotated, Self

from pydantic import BaseModel, Field, model_validator

Chance = Annotated[int, Field(ge=0, le=100)]


class GameSettings(BaseModel):
    """Numbers of one game. All chances are percent, rolls are D100."""

    events_per_bunker: int = Field(default=5, ge=1, le=20)
    lives_per_bunker: int = Field(default=3, ge=1, le=20)
    main_base_chance: Chance = 60
    reserve_base_chance: Chance = 45
    final_base_chance: Chance = 50
    # Both limits work in both directions: 15 means -15 to +15.
    modifier_limit: Chance = 15
    modifiers_total_limit: Chance = 35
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
