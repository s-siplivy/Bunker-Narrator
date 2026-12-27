"""Sound effects, generated in code so that there is nothing to license."""

from collections.abc import Callable
from enum import StrEnum

import numpy as np

Harmonics = tuple[tuple[int, float], ...]  # (multiple of the base frequency, amplitude)

BELL: Harmonics = ((1, 1.0), (2, 0.3), (3, 0.1))
BRASS: Harmonics = ((1, 1.0), (2, 0.5), (3, 0.35), (5, 0.15))


class Effect(StrEnum):
    DICE = "dice"
    CRITICAL_SUCCESS = "critical_success"
    SUCCESS = "success"
    FAILURE = "failure"
    CRITICAL_FAILURE = "critical_failure"
    TRANSITION = "transition"


def make_effect(effect: Effect, rate: int) -> np.ndarray:
    """Generate the samples of an effect; every call gives the same."""
    make, peak = _EFFECTS[effect]
    audio = make(rate)
    audio *= 10 ** (peak / 20) / np.abs(audio).max()
    fade = int(0.01 * rate)
    audio[-fade:] *= np.linspace(1, 0, fade)
    return audio.astype(np.float32)


def _dice(rate: int) -> np.ndarray:
    """Shaken in the hand, thrown, and bouncing until it lies still."""
    rng = np.random.default_rng(7)
    hits = [
        (at, rng.uniform(1400, 2600), rng.uniform(0.25, 0.55))
        for at in np.cumsum(rng.uniform(0.03, 0.09, 26))
    ]
    at, gap, loudness = hits[-1][0] + 0.25, 0.1, 1.0
    while gap < 0.45:
        hits.append((at, rng.uniform(700, 1100), loudness))
        at, gap, loudness = at + gap, gap * 1.25, loudness * 0.8
    audio = np.zeros(int((at + 0.1) * rate))
    for start, frequency, loudness in hits:
        _add(audio, start, loudness * _click(rate, rng, frequency), rate)
    return audio


def _click(rate: int, rng: np.random.Generator, frequency: float) -> np.ndarray:
    t = _time(0.045, rate)
    body = np.sin(2 * np.pi * frequency * t) * np.exp(-t * 160)
    noise = _low_pass(rng.standard_normal(len(t)), 5000, rate) * np.exp(-t * 260)
    return 0.6 * body + 0.8 * noise


def _critical_success(rate: int) -> np.ndarray:
    """The run of the success, an octave further, into a long chord."""
    run = [523.25, 659.25, 783.99, 1046.5, 1318.5, 1568.0]
    audio = np.zeros(int(2.6 * rate))
    for index, frequency in enumerate(run):
        _add(audio, index * 0.09, _tone(rate, frequency, 0.6, 6, BELL), rate)
    for frequency in (523.25, 783.99, 1046.5, 1318.5):
        _add(audio, 0.6, 0.6 * _tone(rate, frequency, 2.0, 1.8, BELL), rate)
    return audio


def _success(rate: int) -> np.ndarray:
    return _melody(rate, [523.25, 659.25, 783.99, 1046.5], 0.09, 0.6, 6, BELL)


def _failure(rate: int) -> np.ndarray:
    return _melody(rate, [233.08, 196.0, 155.56], 0.26, 0.7, 4, BRASS)


def _critical_failure(rate: int) -> np.ndarray:
    """The fall of the failure, deeper, into a dissonance and a rumble."""
    rng = np.random.default_rng(5)
    audio = np.zeros(int(3.0 * rate))
    for index, frequency in enumerate([233.08, 196.0, 155.56, 116.54]):
        _add(audio, index * 0.24, _tone(rate, frequency, 0.7, 4, BRASS), rate)
    for frequency in (103.83, 110.0, 155.56):
        _add(audio, 0.96, 0.7 * _tone(rate, frequency, 2.0, 1.6, BRASS), rate)
    t = _time(2.0, rate)
    rumble = _low_pass(rng.standard_normal(len(t)), 220, rate) * np.exp(-t * 2.2)
    _add(audio, 0.96, 6 * rumble, rate)
    return audio


def _transition(rate: int) -> np.ndarray:
    rng = np.random.default_rng(3)
    t = _time(1.4, rate)
    swell = np.sin(np.pi * t / t[-1]) ** 2
    pad = sum(np.sin(2 * np.pi * f * t) for f in (220.0, 329.63, 440.5)) / 3
    return swell * (pad + 0.5 * _low_pass(rng.standard_normal(len(t)), 900, rate))


# With the peak in dBFS: the effects stay below the voices, which peak near -3.
_EFFECTS: dict[Effect, tuple[Callable[[int], np.ndarray], float]] = {
    Effect.DICE: (_dice, -10),
    Effect.CRITICAL_SUCCESS: (_critical_success, -9),
    Effect.SUCCESS: (_success, -12),
    Effect.FAILURE: (_failure, -11),
    Effect.CRITICAL_FAILURE: (_critical_failure, -8),
    Effect.TRANSITION: (_transition, -15),
}


def _melody(
    rate: int, notes: list[float], step: float, length: float, decay: float, harmonics: Harmonics
) -> np.ndarray:
    audio = np.zeros(int((step * (len(notes) - 1) + length) * rate) + 1)
    for index, frequency in enumerate(notes):
        _add(audio, index * step, _tone(rate, frequency, length, decay, harmonics), rate)
    return audio


def _tone(
    rate: int, frequency: float, length: float, decay: float, harmonics: Harmonics
) -> np.ndarray:
    t = _time(length, rate)
    wave = sum(a * np.sin(2 * np.pi * frequency * multiple * t) for multiple, a in harmonics)
    return wave * np.exp(-t * decay) * np.minimum(1, t / 0.01)


def _low_pass(audio: np.ndarray, cutoff: float, rate: int) -> np.ndarray:
    """Second-order Butterworth, applied to the spectrum."""
    frequencies = np.fft.rfftfreq(len(audio), 1 / rate)
    return np.fft.irfft(np.fft.rfft(audio) / np.sqrt(1 + (frequencies / cutoff) ** 4), n=len(audio))


def _add(audio: np.ndarray, start: float, sound: np.ndarray, rate: int) -> None:
    index = int(start * rate)
    sound = sound[: len(audio) - index]
    audio[index : index + len(sound)] += sound


def _time(length: float, rate: int) -> np.ndarray:
    return np.arange(int(length * rate)) / rate
