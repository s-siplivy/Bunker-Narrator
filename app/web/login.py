"""First start, login and logout."""

from typing import Annotated

from fastapi import APIRouter, Form, Request, Response
from fastapi.responses import RedirectResponse

from app.core import db, users
from app.web.auth import clear_login_cookie, current_user, set_login_cookie
from app.web.templating import templates

router = APIRouter()

# Optional, so that an empty field shows our message and not a validation error in JSON.
FormText = Annotated[str, Form()]


@router.get("/setup")
def setup_page(request: Request) -> Response:
    """Show the first-start page while there are no users."""
    if _any_user_exists(request):
        return RedirectResponse("/login", status_code=303)
    return _setup_form(request)


@router.post("/setup")
def setup(
    request: Request, name: FormText = "", password: FormText = "", repeat: FormText = ""
) -> Response:
    """Create the admin and log in."""
    if _any_user_exists(request):
        return RedirectResponse("/login", status_code=303)
    name = name.strip()
    if not name:
        return _setup_form(request, name, "Введите имя.")
    if problem := password_problem(password, repeat):
        return _setup_form(request, name, problem)
    with db.connect(request.app.state.config.db_path) as conn:
        created = users.create_first_admin(conn, name, password)
    if not created:
        return RedirectResponse("/login", status_code=303)
    return login(request, name, password)


@router.get("/login")
def login_page(request: Request) -> Response:
    """Show the login page."""
    if not _any_user_exists(request):
        return RedirectResponse("/setup", status_code=303)
    if current_user(request):
        return RedirectResponse("/", status_code=303)
    return templates.TemplateResponse(request, "login.html")


@router.post("/login")
def login(request: Request, name: FormText = "", password: FormText = "") -> Response:
    """Check the password and set the login cookie."""
    name = name.strip()
    with db.connect(request.app.state.config.db_path) as conn:
        user = users.check_login(conn, name, password)
    if user is None:
        context = {"name": name, "error": "Неверное имя или пароль."}
        return templates.TemplateResponse(request, "login.html", context, status_code=401)
    response = RedirectResponse("/", status_code=303)
    set_login_cookie(request, response, user)
    return response


@router.post("/logout")
def logout() -> Response:
    """Forget the login in this browser."""
    response = RedirectResponse("/login", status_code=303)
    clear_login_cookie(response)
    return response


def password_problem(password: str, repeat: str) -> str:
    """Say in Russian why a new password is refused; empty when it is fine."""
    if len(password) < users.MIN_PASSWORD_LENGTH:
        return f"Пароль должен быть не короче {users.MIN_PASSWORD_LENGTH} символов."
    return "" if password == repeat else "Пароли не совпадают."


def _any_user_exists(request: Request) -> bool:
    with db.connect(request.app.state.config.db_path) as conn:
        return users.any_user_exists(conn)


def _setup_form(request: Request, name: str = "", error: str = "") -> Response:
    context = {"name": name, "error": error, "min_length": users.MIN_PASSWORD_LENGTH}
    status_code = 400 if error else 200
    return templates.TemplateResponse(request, "setup.html", context, status_code=status_code)
