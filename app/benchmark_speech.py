"""Console command that measures the speech engine: python -m app.benchmark_speech."""

import argparse
import sys
import tempfile
import time
from pathlib import Path

from app.core.config import load_config
from app.speech.effects import Effect
from app.speech.errors import SpeechError
from app.speech.recording import Item, Line, Pause, record
from app.speech.silero import THREADS, open_silero
from app.speech.voices import NARRATOR_VOICE, SYSTEM_VOICE, VOICES

SCENE: list[Item] = [
    Line("Событие первое. Отказ фильтрации.", SYSTEM_VOICE),
    Line(
        "На двенадцатый день датчики воздуха подняли тревогу. Старые фильтры забились пеплом, и в"
        " жилом отсеке стало трудно дышать. До утра запаса кислорода не хватит.",
        NARRATOR_VOICE,
    ),
    Line("Шанс успеха: 65%. Нужно выбросить от 1 до 65.", SYSTEM_VOICE),
    Effect.DICE,
    Line("Выпало 42. Успех.", SYSTEM_VOICE),
    Effect.SUCCESS,
    Line("Дайте мне час и всё, что есть из ткани. Соберу фильтр из того, что осталось.", VOICES[3]),
    Pause(0.5),
]


def main() -> None:
    """Record a short track in the way the app does and print what it took."""
    parser = argparse.ArgumentParser(prog="python -m app.benchmark_speech", description=__doc__)
    parser.add_argument("--threads", type=int, default=THREADS, help="default: %(default)s")
    parser.add_argument("--scenes", type=int, default=5, help="30 seconds each, default 5")
    options = parser.parse_args()

    print("Loading the model; the first time it is downloaded (148 MB).")
    try:
        started = time.perf_counter()
        with open_silero(load_config().models_dir, options.threads) as say:
            loaded = time.perf_counter()
            with tempfile.TemporaryDirectory() as directory:
                path = Path(directory) / "benchmark.mp3"
                seconds = record(SCENE * options.scenes, say, path, lambda done, total: None)
            finished = time.perf_counter()
    except SpeechError as error:
        sys.exit(str(error))

    ratio = (finished - loaded) / seconds
    print(f"Loading:              {loaded - started:.1f} s")
    print(f"Audio:                {seconds:.0f} s in {finished - loaded:.1f} s of work")
    print(f"Work per audio second: {ratio:.3f} s")
    print(f"A 10-minute track:    {(loaded - started + ratio * 600) / 60:.1f} min")
    print(f"Peak memory:          {_peak_memory()}")


def _peak_memory() -> str:
    try:
        import resource
    except ImportError:
        return "not measured on Windows"
    return f"{resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024:.0f} MB"


if __name__ == "__main__":
    main()
