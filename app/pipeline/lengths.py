"""How long the finished track should be.

Measured with real speech and the default rules: a word of the story takes 0.43 seconds.
The rest of an event (title, chance, roll, effects, pauses) takes about 19 seconds in a brief track,
25 in a normal one and 30 in a detailed one, so the story gets what is left. The budgets are older:
they were chosen when the cards were still named aloud, which took 6, 8 and 15 seconds more.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class Length:
    """Budgets of one preset. The minutes in the labels are for the default number of events."""

    label: str
    story_words: int  # of the whole game; the epilogue comes on top
    max_event_words: int
    description_words: int
    introduction_words: int  # the description plus what has happened before
    named_cards: int  # the strongest of one event, for the writer of the story
    tells_range: bool = True  # "Нужно выбросить от одного до ..."; it only repeats the chance
    # Short pauses, no numbers of events, and the transition sound only between the chapters.
    is_terse: bool = False


MIN_EVENT_WORDS = 12
LENGTHS = {
    "brief": Length("Короткая, 4–7 минут", 130, 25, 10, 14, 2, tells_range=False, is_terse=True),
    "normal": Length("Обычная, 7–10 минут", 205, 60, 16, 24, 3, tells_range=False),
    "detailed": Length("Подробная, около 15 минут", 600, 150, 32, 40, 8),
}
DEFAULT_LENGTH = "normal"
