"""How long the finished track should be.

Measured with real speech: a word takes 0.43 seconds. Titles, chances, rolls, effects and pauses of
an event take about 25 seconds whatever its story is, so the story gets what is left.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class Length:
    """Budgets of one preset. The minutes in the labels are for the default number of events."""

    label: str
    story_words: int  # of the whole game; the epilogue comes on top
    max_event_words: int
    description_words: int


MIN_EVENT_WORDS = 15
# The spoken introduction is the description plus what has happened before.
MORE_INTRODUCTION_WORDS = 12
LENGTHS = {
    "brief": Length("Короткая, до 8 минут", 165, 40, 12),
    "normal": Length("Обычная, 8–10 минут", 360, 70, 25),
    "detailed": Length("Подробная, 12–15 минут", 1000, 150, 45),
}
DEFAULT_LENGTH = "normal"
