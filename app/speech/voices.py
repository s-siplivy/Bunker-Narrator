"""Who speaks with which voice."""

from collections import Counter
from collections.abc import Mapping, Sequence
from typing import Literal

from pydantic import BaseModel, ConfigDict


class Voice(BaseModel):
    """A speaker of the engine with SSML prosody."""

    model_config = ConfigDict(frozen=True)

    speaker: str
    gender: Literal["male", "female"]
    pitch: Literal["low", "medium", "high"] = "medium"
    rate: Literal["slow", "medium", "fast"] = "medium"


NARRATOR_VOICE = Voice(speaker="aidar", gender="male")
SYSTEM_VOICE = Voice(speaker="xenia", gender="female", rate="fast")

# In order of preference. The last ones share a speaker with the narrator and the system voice.
VOICES = (
    Voice(speaker="eugene", gender="male"),
    Voice(speaker="baya", gender="female"),
    Voice(speaker="kseniya", gender="female"),
    Voice(speaker="eugene", gender="male", pitch="low"),
    Voice(speaker="baya", gender="female", pitch="low"),
    Voice(speaker="eugene", gender="male", pitch="high"),
    Voice(speaker="kseniya", gender="female", pitch="high"),
    Voice(speaker="eugene", gender="male", pitch="low", rate="slow"),
    Voice(speaker="baya", gender="female", pitch="high", rate="fast"),
    Voice(speaker="eugene", gender="male", pitch="high", rate="fast"),
    Voice(speaker="kseniya", gender="female", pitch="low", rate="slow"),
    Voice(speaker="aidar", gender="male", pitch="low"),
    Voice(speaker="xenia", gender="female", pitch="low"),
    Voice(speaker="aidar", gender="male", pitch="high"),
    Voice(speaker="xenia", gender="female", pitch="high"),
)


def assign_voices(bunkers: Sequence[Mapping[str, str]]) -> dict[str, Voice]:
    """Give every character a voice. Each bunker maps character ids to genders.

    A gender other than "male" and "female" accepts any voice. Repeats within a bunker come last,
    because its characters talk to each other.
    """
    assigned: dict[str, Voice] = {}
    for bunker in bunkers:
        in_bunker: Counter[Voice] = Counter()
        everywhere = Counter(assigned.values())
        # Those who accept any voice choose last, so that they do not take a scarce one.
        for character, gender in sorted(
            bunker.items(), key=lambda item: item[1] not in ("male", "female")
        ):
            fitting = [v for v in VOICES if v.gender == gender] or VOICES
            # min keeps the order of preference among equals.
            voice = min(fitting, key=lambda v: (in_bunker[v], everywhere[v]))
            assigned[character] = voice
            in_bunker[voice] += 1
    return assigned
