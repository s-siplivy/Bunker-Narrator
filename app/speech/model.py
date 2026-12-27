"""The file of the voice model: downloaded once, checked every time before it is loaded."""

import hashlib
import logging
import shutil
import threading
import time
import urllib.request
from http.client import HTTPException
from pathlib import Path
from typing import BinaryIO
from uuid import uuid4

from app.speech.errors import SpeechError

logger = logging.getLogger(__name__)

URL = "https://models.silero.ai/models/tts/ru/v5_6_ru.pt"
SHA256 = "04cc9b1d08ce38bcaa9d02c488d80d3e6806d17f7eaa7c95982f36a3cbf50b2e"
FILE = "v5_6_ru.pt"
TIMEOUT = 30.0  # seconds without any data
ABANDONED_AFTER = 3600.0  # seconds since the last write to a partial file

UNREACHABLE = (
    "Не получилось скачать голос для озвучки (148 МБ). Проверьте интернет и свободное место на"
    " сервере и попробуйте ещё раз."
)
DAMAGED = "Голос для озвучки скачался с ошибкой. Попробуйте ещё раз."

_downloading = threading.Lock()


def prefetch_model(directory: Path) -> None:
    """Download the model unless it is there. A failure is only logged: the audio stage retries."""
    try:
        _fetch(directory)
    except SpeechError:
        logger.warning("the voice model is not there yet; the first story will try again")


def open_model(directory: Path) -> BinaryIO:
    """Return the open model file, downloaded if it is missing or damaged. Raises SpeechError.

    Loading runs code from the file. So the hash is checked on every call, and the caller has to
    load from this very handle: a file that is swapped in the meantime is not read.
    """
    path = _fetch(directory)
    file = path.open("rb")
    if _is_intact(file):
        return file
    file.close()
    logger.warning("the voice model is damaged and will be downloaded again")
    path.unlink(missing_ok=True)
    file = _fetch(directory).open("rb")
    if _is_intact(file):
        return file
    file.close()
    raise SpeechError(DAMAGED)


def _fetch(directory: Path) -> Path:
    """Return the path of the model; whoever comes second waits for the download."""
    path = directory / FILE
    with _downloading:
        if not path.exists():
            _download(path)
    return path


def _download(path: Path) -> None:
    logger.info("downloading the voice model")
    # The benchmark is another process and may download at the same time, so each has its own file.
    part = path.with_suffix(f".{uuid4().hex}.part")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        _remove_abandoned(path.parent)
        with urllib.request.urlopen(URL, timeout=TIMEOUT) as source, part.open("x+b") as target:
            shutil.copyfileobj(source, target)
            if not _is_intact(target):
                raise SpeechError(DAMAGED)
        if not path.exists():  # else the other process was faster
            part.replace(path)
    except (OSError, HTTPException) as error:
        logger.warning("the download of the voice model failed: %s", error)
        raise SpeechError(UNREACHABLE) from None
    finally:
        part.unlink(missing_ok=True)
    logger.info("the voice model is ready")


def _remove_abandoned(directory: Path) -> None:
    """Delete what a killed process left behind, but no download that is still running."""
    for part in directory.glob("*.part"):
        if time.time() - part.stat().st_mtime > ABANDONED_AFTER:
            part.unlink(missing_ok=True)


def _is_intact(file: BinaryIO) -> bool:
    file.seek(0)
    is_intact = hashlib.file_digest(file, "sha256").hexdigest() == SHA256
    file.seek(0)
    return is_intact
