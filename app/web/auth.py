"""Login cookie, the login requirement for pages and the cross-site request check."""

from typing import Annotated
from urllib.parse import urlsplit

from fastapi import Depends, HTTPException, Request, Response
from fastapi.responses import RedirectResponse
from itsdangerous import BadData, URLSafeTimedSerializer

from app.core import db, users
from app.core.security import derive_key

# Browsers share cookies between all ports of a host, so the name must be specific.
COOKIE_NAME = "bunker_login"
LOGIN_SECONDS = 30 * 24 * 60 * 60


class LoginRequired(Exception):
    """The page needs a login and the request has none."""


def set_login_cookie(request: Request, response: Response, user: users.User) -> None:
    """Log the user in for 30 days."""
    # No Secure flag: the app is served over plain HTTP.
    response.set_cookie(
        COOKIE_NAME,
        _signer(request).dumps([user.id, user.login_key]),
        max_age=LOGIN_SECONDS,
        httponly=True,
        samesite="lax",
    )


def clear_login_cookie(response: Response) -> None:
    """Log the user out in this browser."""
    response.delete_cookie(COOKIE_NAME, httponly=True, samesite="lax")


def current_user(request: Request) -> users.User | None:
    """Return the logged-in user, if any."""
    try:
        user_id, login_key = _signer(request).loads(
            request.cookies.get(COOKIE_NAME, ""), max_age=LOGIN_SECONDS
        )
    except BadData:
        return None
    with db.connect(request.app.state.config.db_path) as conn:
        user = users.get_user(conn, user_id)
    return user if user and user.login_key == login_key else None


def require_user(request: Request) -> users.User:
    """Return the logged-in user or send the browser to the login page."""
    user = current_user(request)
    if user is None:
        raise LoginRequired
    return user


CurrentUser = Annotated[users.User, Depends(require_user)]


def require_admin(user: CurrentUser) -> users.User:
    """Return the logged-in admin or refuse."""
    if not user.is_admin:
        raise HTTPException(403, "Эта страница только для администратора.")
    return user


AdminUser = Annotated[users.User, Depends(require_admin)]


def redirect_to_login(request: Request, exc: Exception) -> Response:
    """Answer LoginRequired. The login page itself leads to the first-start page if needed."""
    return RedirectResponse("/login", status_code=303)


async def reject_cross_site(request: Request) -> None:
    """Refuse state-changing requests that another site or another port sent.

    Browsers always add Origin to such requests. SameSite alone does not tell ports apart.
    Async, because it is too short to be worth a thread.
    """
    if request.method in ("GET", "HEAD", "OPTIONS"):
        return
    origin = request.headers.get("origin")
    if origin is None:
        return
    try:
        is_same = urlsplit(origin).netloc == request.headers.get("host")
    except ValueError:  # such as "http://["
        is_same = False
    if not is_same:
        raise HTTPException(403, "Cross-site request")


def _signer(request: Request) -> URLSafeTimedSerializer:
    return URLSafeTimedSerializer(derive_key(request.app.state.secret, "cookies"))
