"""Steps of a game in the browser, shared by several tests."""

import re
from io import BytesIO

from fastapi.testclient import TestClient
from PIL import Image

from app.core import db
from app.core.config import load_config
from app.core.sessions import Status
from app.pipeline.state import SessionState

PASSWORD = "correct horse"


def picture(color: str = "white", size: tuple[int, int] = (60, 40)) -> bytes:
    """A small JPEG."""
    buffer = BytesIO()
    Image.new("RGB", size, color).save(buffer, "JPEG")
    return buffer.getvalue()


def files(**zones: int) -> list[tuple[str, tuple[str, bytes, str]]]:
    """Form files: the given number of photos for each zone."""
    return [
        (f"{zone}.photos", (f"{zone}{index}.jpg", picture(), "image/jpeg"))
        for zone, count in zones.items()
        for index in range(count)
    ]


def work(client: TestClient) -> None:
    """Do everything that waits for the worker."""
    client.app.state.worker.run_pending()


def stored(session_id: int = 1) -> tuple[Status, SessionState]:
    """Status and state as they are saved."""
    with db.connect(load_config().db_path) as conn:
        row = conn.execute("SELECT * FROM sessions WHERE id = ?", (session_id,)).fetchone()
    return Status(row["status"]), SessionState.model_validate_json(row["state"])


def audio_path(session_id: int = 1) -> str:
    """Address of the current recording."""
    name = stored(session_id)[1].audio_file
    assert name
    return f"/sessions/{session_id}/{name}"


def start(client: TestClient, form: dict[str, str] | None = None, **zones: int) -> str:
    """Create a session, let the photos be recognised and return the review page."""
    page = client.post(
        "/sessions", data=form or {}, files=files(**(zones or {"scenario": 1, "main": 2}))
    )
    assert page.url.path == "/sessions/1", page.text
    work(client)
    return client.get("/sessions/1").text


def review_form(html: str) -> dict[str, str]:
    """The fields of the review page as a browser would send them."""
    html = html.split("<template")[0]
    form = {}
    for tag in re.findall(r"<input[^>]*>", html):
        name, value = re.search(r'name="([^"]+)"', tag), re.search(r'value="([^"]*)"', tag)
        if 'type="file"' in tag or ('type="checkbox"' in tag and "checked" not in tag):
            continue
        form[name[1]] = value[1] if value else ""
    form |= dict(re.findall(r'<textarea name="([^"]+)"[^>]*>([^<]*)</textarea>', html))
    for name, options in re.findall(r'<select name="([^"]+)">(.*?)</select>', html, re.S):
        chosen = re.search(r'value="([^"]+)" selected', options)
        form[name] = (chosen or re.search(r'value="([^"]+)"', options))[1]
    return form


def send(client: TestClient, form: dict[str, str], action: str, **zones: int):
    """Press a button on the review page."""
    return client.post(
        "/sessions/1/review", data=form | {"action": action}, files=files(**zones) or None
    )
