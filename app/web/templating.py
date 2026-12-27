"""Shared template renderer."""

import re
from pathlib import Path

from fastapi.templating import Jinja2Templates

WEB_DIR = Path(__file__).parent


def strip_stress(text: str) -> str:
    """Remove the "+" that marks a stressed vowel for the speech engine."""
    return re.sub(r"\+(?=[аеёиоуыэюя])", "", text, flags=re.IGNORECASE)


def format_size(size: int) -> str:
    """Show a number of bytes in Russian."""
    if size < 1_000_000:
        return f"{(size + 999) // 1000} КБ"
    return f"{size / 1_000_000:.1f} МБ".replace(".", ",")


templates = Jinja2Templates(WEB_DIR / "templates")
templates.env.filters["plain"] = strip_stress
templates.env.filters["size"] = format_size
