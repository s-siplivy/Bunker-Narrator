"""Shared template renderer."""

import re
from pathlib import Path

from fastapi.templating import Jinja2Templates

WEB_DIR = Path(__file__).parent


def strip_stress(text: str) -> str:
    """Remove the "+" that marks a stressed vowel for the speech engine."""
    return re.sub(r"\+(?=[аеёиоуыэюя])", "", text, flags=re.IGNORECASE)


templates = Jinja2Templates(WEB_DIR / "templates")
templates.env.filters["plain"] = strip_stress
