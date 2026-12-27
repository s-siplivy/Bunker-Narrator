"""Uploaded photos are re-encoded."""

from io import BytesIO
from pathlib import Path

import pytest
from PIL import Image

from app.pipeline import photos
from app.pipeline.photos import SMALL_SIDE, PhotoError, small_copy, store_photo


def encoded(image: Image.Image, kind: str, **options) -> BytesIO:
    """The image as an uploaded file."""
    buffer = BytesIO()
    image.save(buffer, kind, **options)
    buffer.seek(0)
    return buffer


def test_photo_is_turned_reduced_and_stripped(tmp_path: Path) -> None:
    image = Image.new("RGB", (3000, 1500), "white")
    image.paste("red", (0, 0, 1500, 1500))
    exif = Image.Exif()
    exif[0x0112] = 6  # must be turned clockwise
    exif[0x010F] = "PhoneMaker"

    upload = encoded(image, "JPEG", exif=exif, comment=b"private comment")
    path = tmp_path / store_photo(upload, tmp_path)

    with Image.open(path) as saved:
        assert (saved.format, saved.size) == ("JPEG", (1000, 2000))
        assert saved.getpixel((500, 100))[1] < 50 < 200 < saved.getpixel((500, 1900))[1]
        assert not saved.getexif()
    content = path.read_bytes()
    assert b"PhoneMaker" not in content and b"private" not in content


@pytest.mark.parametrize(("kind", "mode"), [("HEIF", "RGB"), ("PNG", "RGBA"), ("PNG", "P")])
def test_other_formats_become_jpeg(tmp_path: Path, kind: str, mode: str) -> None:
    upload = encoded(Image.new(mode, (64, 48)), kind)

    with Image.open(tmp_path / store_photo(upload, tmp_path)) as saved:
        assert (saved.format, saved.mode, saved.size) == ("JPEG", "RGB", (64, 48))


def test_small_copy(tmp_path: Path) -> None:
    upload = encoded(Image.new("RGB", (1500, 3000), "red"), "JPEG")
    path = tmp_path / store_photo(upload, tmp_path)

    with Image.open(BytesIO(small_copy(path))) as small:
        assert (small.format, small.size) == ("JPEG", (SMALL_SIDE // 2, SMALL_SIDE))
    assert list(tmp_path.iterdir()) == [path]


def test_bad_files_leave_nothing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    good = encoded(Image.new("RGB", (200, 200)), "JPEG").getvalue()
    gif = encoded(Image.new("P", (20, 20)), "GIF").getvalue()
    for content in (b"", b"text", good[: len(good) // 2], gif):
        with pytest.raises(PhotoError):
            store_photo(BytesIO(content), tmp_path)

    monkeypatch.setattr(photos, "MAX_PIXELS", 200 * 200 - 1)
    with pytest.raises(PhotoError, match="разрешение"):
        store_photo(BytesIO(good), tmp_path)
    assert not list(tmp_path.iterdir())
