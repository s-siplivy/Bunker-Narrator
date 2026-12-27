"""Web application entry point: uvicorn --factory app.main:create_app."""

from fastapi import Depends, FastAPI
from fastapi.staticfiles import StaticFiles

from app.core.config import load_config
from app.core.db import init_db
from app.core.security import load_secret
from app.web import admin, login, sessions
from app.web.auth import LoginRequired, redirect_to_login, reject_cross_site
from app.web.templating import WEB_DIR


def create_app() -> FastAPI:
    """Prepare the data directory and build the application.

    A factory, so that importing this module never touches the data directory.
    """
    config = load_config()
    init_db(config.db_path)

    app = FastAPI(
        title="BunkerManager",
        dependencies=[Depends(reject_cross_site)],
        openapi_url=None,  # also turns off the public /docs pages
    )
    app.state.config = config
    app.state.secret = load_secret(config)
    app.add_exception_handler(LoginRequired, redirect_to_login)
    app.mount("/static", StaticFiles(directory=WEB_DIR / "static"), name="static")
    app.include_router(login.router)
    app.include_router(sessions.router)
    app.include_router(admin.router)

    @app.get("/health")
    def health() -> dict[str, str]:
        """Report that the server is up."""
        return {"status": "ok"}

    return app
