"""Shared template renderer."""

import hashlib
import re
from pathlib import Path

from fastapi.templating import Jinja2Templates
from markupsafe import Markup

WEB_DIR = Path(__file__).parent


def strip_stress(text: str) -> str:
    """Remove the "+" that marks a stressed vowel for the speech engine, also a misplaced one."""
    return re.sub(r"\+(?=[аеёиоуыэюя])|(?<=[а-яё])\+", "", text, flags=re.IGNORECASE)


def format_size(size: int) -> str:
    """Show a number of bytes in Russian."""
    if size < 1_000_000:
        return f"{(size + 999) // 1000} КБ"
    return f"{size / 1_000_000:.1f} МБ".replace(".", ",")


def _static_url(name: str) -> str:
    """Return an address that changes with the file, so an update reaches every browser at once."""
    version = hashlib.sha256((WEB_DIR / "static" / name).read_bytes()).hexdigest()[:12]
    return f"/static/{name}?v={version}"


def _inline_css() -> Markup:
    """Return our own style sheet for a page that has to work without the server."""
    return Markup((WEB_DIR / "static" / "style.css").read_text(encoding="utf-8"))


templates = Jinja2Templates(WEB_DIR / "templates")
templates.env.filters["plain"] = strip_stress
templates.env.filters["size"] = format_size
templates.env.globals["static_url"] = _static_url
templates.env.globals["inline_css"] = _inline_css
