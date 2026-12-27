"""Uploaded photos: checked, turned upright, reduced and stored as JPEG."""

import logging
import secrets
import threading
from io import BytesIO
from pathlib import Path
from typing import BinaryIO

from PIL import Image, ImageOps
from pillow_heif import register_heif_opener

logger = logging.getLogger(__name__)

register_heif_opener()  # photos from iPhones

FORMATS = ("JPEG", "PNG", "WEBP", "HEIF")
MAX_PIXELS = 64_000_000  # enough for the 48 and 50 megapixel modes of phones
# Claude allows at most 3000 px per side when a request has more than 20 images.
MAX_SIDE = 2000
JPEG_QUALITY = 85
SMALL_SIDE = 400  # enough for the squares on a page, also on a sharp phone screen

# Held while photos are added to a session and while its directory is deleted.
directory_lock = threading.Lock()

# A decoded photo can take 200 MB, so only one at a time.
_decoding = threading.Lock()


class PhotoError(Exception):
    """The upload is not a usable photo. The text is Russian and safe to show."""


def store_photo(upload: BinaryIO, directory: Path) -> str:
    """Store a re-encoded copy and return its file name. Raises PhotoError."""
    directory.mkdir(parents=True, exist_ok=True)
    name = f"{secrets.token_hex(8)}.jpg"
    path = directory / name
    with _decoding:
        image = _load(upload)
        try:
            image.save(path, "JPEG", quality=JPEG_QUALITY)
        except BaseException:
            path.unlink(missing_ok=True)
            raise
    return name


def small_copy(path: Path) -> bytes:
    """Return a stored photo as a small JPEG. Quick enough to need no second file on the disk."""
    buffer = BytesIO()
    with Image.open(path, formats=("JPEG",)) as image:
        image.thumbnail((SMALL_SIDE, SMALL_SIDE))  # decodes at a reduced size
        image.save(buffer, "JPEG", quality=JPEG_QUALITY)
    return buffer.getvalue()


def _load(upload: BinaryIO) -> Image.Image:
    try:
        image = Image.open(upload, formats=FORMATS)
        # Checked before the pixels are decoded.
        if image.width * image.height > MAX_PIXELS:
            raise PhotoError("слишком большое разрешение, уменьшите его в настройках камеры")
        if image.mode not in ("RGB", "L", "CMYK"):
            image = image.convert("RGBA")
        image.thumbnail((MAX_SIDE, MAX_SIDE))  # a JPEG is already decoded at a reduced size
        image = ImageOps.exif_transpose(image)
        if image.mode == "RGBA":
            background = Image.new("RGB", image.size, "white")
            background.paste(image, mask=image.getchannel("A"))
            image = background
        image = image.convert("RGB")
    except PhotoError:
        raise
    except Exception as error:  # broken files raise almost anything
        logger.info("unreadable photo: %s", type(error).__name__)
        raise PhotoError("файл не открывается как фото") from None
    image.info.clear()  # comments and the like would be written to the new file
    return image
