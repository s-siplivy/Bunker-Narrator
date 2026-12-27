"""Admin page: user accounts."""

from typing import Annotated

from fastapi import APIRouter, Form, HTTPException, Request, Response
from fastapi.responses import RedirectResponse

from app.core import db, users
from app.web.auth import AdminUser, set_login_cookie
from app.web.errors import Id
from app.web.forms import MAX_NAME
from app.web.login import password_problem
from app.web.templating import templates

router = APIRouter(prefix="/admin/users")

NOTICES = {
    "added": "Пользователь добавлен.",
    "password": "Пароль изменён.",
    "deleted": "Пользователь удалён.",
}
FormText = Annotated[str, Form()]


@router.get("")
def users_page(request: Request, user: AdminUser, done: str = "") -> Response:
    """List the users."""
    return _users_page(request, user, notice=NOTICES.get(done, ""))


@router.post("")
def add(
    request: Request,
    user: AdminUser,
    name: FormText = "",
    password: FormText = "",
    repeat: FormText = "",
    is_admin: FormText = "",
) -> Response:
    """Add a user."""
    name = name.strip()[:MAX_NAME]
    error = "" if name else "Введите имя."
    error = error or password_problem(password, repeat)
    if not error:
        with db.connect(request.app.state.config.db_path) as conn:
            if not users.create_user(conn, name, password, bool(is_admin)):
                error = f"Пользователь «{name}» уже есть."
    if error:
        return _users_page(request, user, error=error, name=name, is_admin=bool(is_admin))
    return _done("added")


@router.post("/{user_id}/password")
def change_password(
    request: Request,
    user: AdminUser,
    user_id: Id,
    password: FormText = "",
    repeat: FormText = "",
) -> Response:
    """Change a password. It ends the old logins of that user, but not this one of an admin."""
    with db.connect(request.app.state.config.db_path) as conn:
        target = users.get_user(conn, user_id)
    if target is None:
        raise HTTPException(404, "Такого пользователя нет.")
    if problem := password_problem(password, repeat):
        return _users_page(request, user, error=f"{target.name}: {problem}")
    with db.connect(request.app.state.config.db_path) as conn:
        users.set_password(conn, target.name, password)
        changed = users.get_user(conn, user_id)
    response = _done("password")
    if changed and user_id == user.id:
        set_login_cookie(request, response, changed)
    return response


@router.post("/{user_id}/delete")
def delete(request: Request, user: AdminUser, user_id: Id) -> Response:
    """Delete another user; the sessions go to the admin who does it."""
    if user_id == user.id:
        return _users_page(request, user, error="Себя удалить нельзя.")
    with db.connect(request.app.state.config.db_path) as conn:
        deleted = users.delete_user(conn, user_id, heir_id=user.id)
    if not deleted:
        raise HTTPException(404, "Такого пользователя нет.")
    return _done("deleted")


def _done(what: str) -> Response:
    return RedirectResponse(f"/admin/users?done={what}", status_code=303)


def _users_page(
    request: Request,
    user: AdminUser,
    notice: str = "",
    error: str = "",
    name: str = "",
    is_admin: bool = False,
) -> Response:
    with db.connect(request.app.state.config.db_path) as conn:
        accounts = users.list_users(conn)
    context = {
        "user": user,
        "accounts": accounts,
        "min_length": users.MIN_PASSWORD_LENGTH,
        "max_name": MAX_NAME,
        "notice": notice,
        "error": error,
        "name": name,
        "is_admin": is_admin,
    }
    status_code = 400 if error else 200
    return templates.TemplateResponse(request, "users.html", context, status_code=status_code)
