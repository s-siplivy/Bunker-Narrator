"""Story tones: a Russian label for the dropdown and an instruction for the prompts."""

from typing import NamedTuple


class Tone(NamedTuple):
    label: str
    instruction: str


DEFAULT_TONE = "neutral"

TONES: dict[str, Tone] = {
    "serious": Tone(
        "Серьёзный",
        "Serious survival drama. Restrained, realistic, with real weight behind every loss."
        " No jokes.",
    ),
    "neutral": Tone(
        "Нейтральный",
        "Neutral adventure storytelling. Clear and lively, neither gloomy nor comic.",
    ),
    "humorous": Tone(
        "Юмористический",
        "Light, warm comedy. Funny situations, quick dialogue and irony; absurd turns are welcome.",
    ),
    "black_humour": Tone(
        "Чёрный юмор",
        "Black humour. Deadpan, cynical jokes about the end of the world and about death;"
        " absurd turns are welcome. Never mock real groups of people.",
    ),
    "dark_horror": Tone(
        "Мрачный хоррор",
        "Dark horror. Slow dread, sounds in the dark, distrust and paranoia. Frighten with"
        " suggestion and atmosphere, not with detailed gore.",
    ),
    "epic": Tone(
        "Эпический",
        "Heroic epic. Grand, solemn language, great deeds and sacrifices, as in a legend that is"
        " told generations later.",
    ),
    "radio_report": Tone(
        "Радиорепортаж",
        "Radio report. The narrator is a reporter on air: present tense, short energetic"
        " sentences, live comments; characters speak as if interviewed.",
    ),
}
