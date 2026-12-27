"""Pages of the game sessions."""

from fastapi import APIRouter, Request, Response

from app.core import db
from app.core.sessions import list_sessions
from app.web.auth import CurrentUser
from app.web.templating import templates

router = APIRouter()


@router.get("/")
def session_list(request: Request, user: CurrentUser) -> Response:
    """Show the sessions the user may see."""
    with db.connect(request.app.state.config.db_path) as conn:
        sessions = list_sessions(conn, user)
    return templates.TemplateResponse(
        request, "sessions.html", {"user": user, "sessions": sessions}
    )
