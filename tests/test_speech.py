"""The voice model file, the effects and the recording. The engine itself is not used here."""

import hashlib
import os
import re
from pathlib import Path

import numpy as np
import pytest
import soundfile

from app.speech import model
from app.speech.effects import Effect, make_effect
from app.speech.errors import SpeechError
from app.speech.model import open_model, prefetch_model
from app.speech.recording import CEILING, Item, Line, Pause, record
from app.speech.silero import SAMPLE_RATE
from app.speech.stress import VOWELS
from app.speech.text import prepare
from app.speech.voices import NARRATOR_VOICE, VOICES, Voice
from tests.conftest import hum

# --- Model file

CONTENT = b"the model"


@pytest.fixture
def server(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """The file behind the download address."""
    path = tmp_path / "remote.pt"
    path.write_bytes(CONTENT)
    monkeypatch.setattr(model, "URL", path.as_uri())
    monkeypatch.setattr(model, "SHA256", hashlib.sha256(CONTENT).hexdigest())
    return path


def read_model(directory: Path) -> bytes:
    with open_model(directory) as file:
        return file.read()


def test_model_is_downloaded_once(server: Path, tmp_path: Path) -> None:
    directory = tmp_path / "models"
    prefetch_model(directory)
    server.unlink()

    assert read_model(directory) == CONTENT
    assert [path.name for path in directory.iterdir()] == [model.FILE]


def test_damaged_model_is_downloaded_again(server: Path, tmp_path: Path) -> None:
    (tmp_path / model.FILE).write_bytes(b"other code")

    assert read_model(tmp_path) == CONTENT


def test_download_next_to_another_process(server: Path, tmp_path: Path) -> None:
    running, abandoned = tmp_path / "v5_6_ru.1.part", tmp_path / "v5_6_ru.2.part"
    running.write_bytes(b"half")
    abandoned.write_bytes(b"half")
    os.utime(abandoned, (0, 0))

    assert read_model(tmp_path) == CONTENT
    assert running.read_bytes() == b"half" and not abandoned.exists()


def test_wrong_download_is_never_kept(server: Path, tmp_path: Path) -> None:
    server.write_bytes(b"other code")
    directory = tmp_path / "models"

    with pytest.raises(SpeechError, match="с ошибкой"):
        open_model(directory)
    assert not list(directory.iterdir())


def test_download_works_after_a_lost_connection(
    server: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    directory = tmp_path / "models"
    with monkeypatch.context() as offline:
        offline.setattr(model, "URL", (tmp_path / "nothing").as_uri())
        prefetch_model(directory)  # does not raise
        with pytest.raises(SpeechError, match="интернет"):
            open_model(directory)

    assert read_model(directory) == CONTENT


# --- Recording


def record_all(items: list[Item], say, path: Path) -> tuple[np.ndarray, list[tuple[int, int]]]:
    """Record and read the MP3 back; also return the reported progress."""
    reports = []
    seconds = record(items, say, path, lambda done, total: reports.append((done, total)))
    audio, rate = soundfile.read(path)
    assert (rate, audio.ndim) == (SAMPLE_RATE, 1)
    assert len(audio) / rate == pytest.approx(seconds, abs=0.1)
    return audio, reports


def test_track_is_mixed_in_order(tmp_path: Path) -> None:
    items = [Line("Один два три четыре пять", NARRATOR_VOICE), Pause(1), Effect.SUCCESS]
    audio, reports = record_all([*items, Line("!!!", NARRATOR_VOICE)], hum, tmp_path / "a.mp3")

    assert reports == [(0, 2), (1, 2)]
    speech, pause = audio[4800:9600], audio[24000:43200]
    assert 0.08 < np.sqrt((speech**2).mean()) < 0.12
    assert np.abs(pause).max() < 0.001
    effect = audio[int(1.3 * SAMPLE_RATE) :]
    assert 0.2 < np.abs(effect).max() < np.abs(speech).max() * 2


@pytest.mark.parametrize("loudness", [0.01, 0.2, 5.0])
def test_nothing_clips(tmp_path: Path, loudness: float) -> None:
    rng = np.random.default_rng(1)

    def spiky(text: str, voice: Voice) -> np.ndarray:
        return (loudness * rng.standard_normal(SAMPLE_RATE) ** 3).astype(np.float32)

    audio, _ = record_all([Line("да", NARRATOR_VOICE)], spiky, tmp_path / "a.mp3")
    assert np.abs(audio).max() < 1
    assert CEILING < 0


@pytest.mark.parametrize("effect", Effect)
def test_effects(effect: Effect) -> None:
    sound = make_effect(effect, SAMPLE_RATE)
    assert 0.1 < np.abs(sound).max() < 0.5 and abs(sound[-1]) < 0.001
    assert np.array_equal(sound, make_effect(effect, SAMPLE_RATE))
    if effect == Effect.DICE:
        assert len(sound) > 2.5 * SAMPLE_RATE


def test_silent_or_unreadable_lines_are_left_out(tmp_path: Path) -> None:
    def say(text: str, voice: Voice) -> np.ndarray:
        if text == "плохо":
            raise ValueError
        return np.zeros(9600, np.float32) if text == "тихо" else hum(text, voice)

    lines = [Line(text, NARRATOR_VOICE) for text in ("плохо", "тихо", "хорошо", "плохо")]
    audio, _ = record_all([*lines, Pause(0.2)], say, tmp_path / "a.mp3")
    assert 0.2 < len(audio) / SAMPLE_RATE < 0.5

    with pytest.raises(ValueError):  # the engine is broken, not the text
        record_all([lines[0]] * 4, say, tmp_path / "b.mp3")


def test_real_model(tmp_path: Path) -> None:
    """Run with BUNKER_TEST_MODELS=<directory with the model>; skipped otherwise."""
    from app.speech.silero import open_silero

    directory = os.environ.get("BUNKER_TEST_MODELS")
    if not directory or not (Path(directory) / model.FILE).exists():
        pytest.skip("no BUNKER_TEST_MODELS")
    nasty = ["б", "ё", "а" * 400, "+а +а", "хм…", "б-б-б", "<speak> & ]]>", "Да?!", "+" * 50 + "я"]
    # Every speaker reads everything; the other voices only change the rate and the pitch.
    speakers = {voice.speaker: voice for voice in VOICES}.values()
    lines = [Line(text, voice) for voice in speakers for text in nasty]
    lines += [Line("Да?!", voice) for voice in VOICES if voice not in speakers]
    with open_silero(Path(directory)) as say:
        audio, _ = record_all([*lines, Pause(0.2)], say, tmp_path / "a.mp3")
    assert np.abs(audio).max() < 1 and len(audio) > 60 * SAMPLE_RATE


def test_stress_of_the_real_model() -> None:
    """The lines that code writes, with the stress they need. Runs like test_real_model."""
    from app.speech.silero import _load

    directory = os.environ.get("BUNKER_TEST_MODELS")
    if not directory or not (Path(directory) / model.FILE).exists():
        pytest.skip("no BUNKER_TEST_MODELS")
    package = _load(Path(directory), 1).packages[0]
    package.unpack_q_model()  # as the engine does before its first sentence
    lines = [
        "судьб+у к+аждого соб+ытия реш+ает брос+ок от одног+о до ста.",
        "крит+ический усп+ех. крит+ический пров+ал. в+ыпала един+ица. в+ыпало с+орок.",
        "основн+ой б+ункер в+ыстоял. рез+ервный б+ункер пот+ерян, а с ним и вся гр+уппа.",
        "меш+ает лень: м+инус од+иннадцать. все к+арты вм+есте: плюс тр+идцать пять.",
        "шанс усп+еха: с+орок проц+ентов. н+ужно в+ыбросить от одног+о до сорок+а.",
        "усп+ех невозм+ожен. усп+ех обесп+ечен. в+ыше шанс быть не м+ожет.",
        "б+ункер тер+яет посл+еднюю жизнь. ост+алось две ж+изни. погиб+ает хир+ург.",
        "н+овое ум+ение: м+еткость. ег+о получ+ает п+овар.",
        "жив+ых не ост+алось. б+ункер пог+иб вм+есте со вс+еми, кто в нём был. игр+а про+играна.",
        "соб+ытие четв+ёртое. соб+ытие од+иннадцатое. фин+ал. эпил+ог.",
        # Not from code, but frequent
        "дверь всё равн+о не откр+ылась. он+и всё равн+о уст+али.",
        "ст+ены дрож+ат, но никт+о не спит. скл+ады опуст+ели.",
    ]
    for line in lines:
        [text] = prepare(line.replace("+", ""))
        said = package.accentor(text, put_yo_homo="+е" not in text)
        # The engine also marks words with one vowel.
        said = re.sub(r"[а-яё+]+", lambda m: m[0] if _vowels(m[0]) > 1 else _plain(m[0]), said)
        assert said == line


def _vowels(word: str) -> int:
    return sum(letter in VOWELS for letter in word)


def _plain(word: str) -> str:
    return word.replace("+", "")
