"""From a list of lines, pauses and effects to one MP3."""

import logging
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import soundfile

from app.speech.effects import Effect, make_effect
from app.speech.silero import SAMPLE_RATE, Say
from app.speech.text import prepare
from app.speech.voices import Voice

logger = logging.getLogger(__name__)

SPEECH_LEVEL = -20.0  # dBFS, mean of the voiced parts
CEILING = -2.0  # dBFS; MP3 can overshoot a little
MAX_GAIN = 12.0  # dB; more would only blow up the noise of a mumbled sound
PIECE_PAUSE = 0.25  # seconds between the pieces of a long line
MP3_LEVEL = 0.72  # gives a constant 112 kbit/s; a constant rate makes seeking exact
# A line that the engine cannot read is left out. More of them mean that the engine is broken.
MAX_SKIPPED = 3


@dataclass(frozen=True)
class Line:
    text: str
    voice: Voice


@dataclass(frozen=True)
class Pause:
    seconds: float


Item = Line | Pause | Effect


def record(
    items: Sequence[Item],
    say: Say,
    path: Path,
    report: Callable[[int, int], None],
    own_stress: Mapping[str, str] | None = None,
) -> float:
    """Speak and mix the items into an MP3 and return its length in seconds.

    report gets the number of finished lines and of all lines; own_stress goes to text.prepare. The
    file is written sound by sound, so a long track never is in memory as a whole.
    """
    samples = 0
    with soundfile.SoundFile(
        path,
        "w",
        samplerate=SAMPLE_RATE,
        channels=1,
        format="MP3",
        subtype="MPEG_LAYER_III",
        compression_level=MP3_LEVEL,
        bitrate_mode="CONSTANT",
    ) as file:
        for sound in _sounds(items, say, report, own_stress):
            file.write(sound)
            samples += len(sound)
    return samples / SAMPLE_RATE


def _sounds(
    items: Sequence[Item],
    say: Say,
    report: Callable[[int, int], None],
    own_stress: Mapping[str, str] | None,
) -> Iterator[np.ndarray]:
    total = sum(isinstance(item, Line) for item in items)
    done = skipped = 0
    for item in items:
        if isinstance(item, Pause):
            yield _silence(item.seconds)
            continue
        if isinstance(item, Effect):
            yield make_effect(item, SAMPLE_RATE)
            continue
        report(done, total)
        for index, piece in enumerate(prepare(item.text, own_stress)):
            try:
                audio = say(piece, item.voice)
            except Exception:
                skipped += 1
                if skipped > MAX_SKIPPED:
                    raise
                logger.warning("skipped a text that cannot be read", exc_info=True)
                continue
            if index:
                yield _silence(PIECE_PAUSE)
            yield _level(_trim(audio))
        done += 1


def _silence(seconds: float) -> np.ndarray:
    return np.zeros(int(seconds * SAMPLE_RATE), np.float32)


def _trim(audio: np.ndarray) -> np.ndarray:
    """Cut the silence at both ends, so that the pauses are ours."""
    loud = np.flatnonzero(np.abs(audio) > _ratio(-45) * np.abs(audio).max(initial=0))
    if not len(loud):
        return audio[:0]
    margin = int(0.04 * SAMPLE_RATE)
    return audio[max(loud[0] - margin, 0) : loud[-1] + margin]


def _level(audio: np.ndarray) -> np.ndarray:
    """Bring a line to the common loudness; the pauses inside do not count."""
    frame = int(0.05 * SAMPLE_RATE)
    if len(audio) < frame:
        return audio[:0]
    frames = audio[: len(audio) // frame * frame].reshape(-1, frame)
    loudness = np.sqrt((frames**2).mean(axis=1))
    voiced = np.sqrt((loudness[loudness > loudness.max() * _ratio(-30)] ** 2).mean())
    audio = _limit(audio * min(_ratio(SPEECH_LEVEL) / voiced, _ratio(MAX_GAIN)))
    fade = int(0.008 * SAMPLE_RATE)
    audio[:fade] *= np.linspace(0, 1, fade)
    audio[-fade:] *= np.linspace(1, 0, fade)
    return audio.astype(np.float32)


def _limit(audio: np.ndarray) -> np.ndarray:
    """Bend the peaks softly below the ceiling."""
    ceiling = _ratio(CEILING)
    knee = 0.7 * ceiling
    size = np.abs(audio)
    bent = knee + (ceiling - knee) * np.tanh((size - knee) / (ceiling - knee))
    return np.where(size > knee, np.sign(audio) * bent, audio)


def _ratio(decibels: float) -> float:
    return 10 ** (decibels / 20)
