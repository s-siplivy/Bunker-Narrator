"""The speech engine: Silero, Russian, on the CPU."""

import ctypes
import gc
import sys
import warnings
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape

import numpy as np

from app.speech.model import open_model
from app.speech.voices import Voice

SAMPLE_RATE = 48000
# More threads gave nothing on the PC, and the pages need a core as well.
THREADS = 1

# What an engine is for the rest of the app: text that went through text.prepare and a voice in,
# mono samples at SAMPLE_RATE out.
Say = Callable[[str, Voice], np.ndarray]


@contextmanager
def open_silero(directory: Path, threads: int = THREADS) -> Iterator[Say]:
    """Load the model from a directory, downloaded if necessary. Raises SpeechError.

    It is dropped at the end: it holds about 450 MB, games are rare, and loading takes seconds in a
    stage that takes minutes.
    """
    loaded = [_load(directory, threads)]

    def say(text: str, voice: Voice) -> np.ndarray:
        prosody = f'<prosody rate="{voice.rate}" pitch="{voice.pitch}">{escape(text)}</prosody>'
        audio = loaded[0].apply_tts(
            ssml_text=f"<speak>{prosody}</speak>",
            speaker=voice.speaker,
            sample_rate=SAMPLE_RATE,
            # Otherwise it turns the marked "см+ел" into "см+ёл". Without such a mark it is left on:
            # it finds "ё" in a text that was written without it.
            put_yo_homo="+е" not in text,
        )
        return audio.numpy()

    try:
        yield say
    finally:
        loaded.clear()
        gc.collect()
        if sys.platform == "linux":
            # Otherwise the C library keeps half of the freed memory for itself.
            ctypes.CDLL(None).malloc_trim(0)


def _load(directory: Path, threads: int) -> Any:
    with open_model(directory) as file:
        import torch  # takes seconds and 200 MB, so not before it is needed

        torch.set_num_threads(threads)
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", SyntaxWarning)  # in the code of the model
            model = torch.package.PackageImporter(file).load_pickle("tts_models", "model")
    model.to(torch.device("cpu"))
    return model
