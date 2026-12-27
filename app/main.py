"""Web application entry point: uvicorn --factory app.main:create_app."""

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from threading import Thread

from fastapi import Depends, FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException
from starlette.types import ASGIApp

from app.core.config import load_config
from app.core.db import init_db
from app.core.security import load_secret
from app.pipeline.worker import Worker
from app.speech.model import prefetch_model
from app.web import admin, admin_stress, admin_users, login, sessions
from app.web.auth import LoginRequired, redirect_to_login, reject_cross_site
from app.web.errors import show_error
from app.web.headers import SecurityHeaders
from app.web.templating import WEB_DIR

MAX_FORM_BYTES = 1_000_000  # routes that take photos have their own limit


class _App(FastAPI):
    def build_middleware_stack(self) -> ASGIApp:
        # add_middleware would miss the error page and the answer to a body that is too large.
        return SecurityHeaders(super().build_middleware_stack())


@asynccontextmanager
async def _run_worker(app: FastAPI) -> AsyncIterator[None]:
    # In the background: the pages work without the voice, and the audio stage waits for it.
    models_dir = app.state.config.models_dir
    Thread(target=prefetch_model, args=(models_dir,), name="prefetch", daemon=True).start()
    app.state.worker.start()
    yield
    app.state.worker.stop()


def create_app() -> FastAPI:
    """Prepare the data directory and build the application.

    A factory, so that importing this module never touches the data directory.
    """
    # uvicorn sets up only its own log; without this the voice download starts and ends unseen.
    logging.basicConfig(format="%(levelname)s:     %(message)s")
    logging.getLogger("app").setLevel(logging.INFO)

    config = load_config()
    init_db(config.db_path)

    app = _App(
        title="Bunker-Narrator",
        dependencies=[Depends(reject_cross_site)],
        openapi_url=None,  # also turns off the public /docs pages
        max_body_size=MAX_FORM_BYTES,
        lifespan=_run_worker,
    )
    app.state.config = config
    app.state.secret = load_secret(config)
    app.state.worker = Worker(config, app.state.secret)
    app.add_exception_handler(LoginRequired, redirect_to_login)
    app.add_exception_handler(HTTPException, show_error)
    app.add_exception_handler(RequestValidationError, show_error)
    app.add_exception_handler(Exception, show_error)
    app.mount("/static", StaticFiles(directory=WEB_DIR / "static"), name="static")
    app.include_router(login.router)
    app.include_router(sessions.router)
    app.include_router(admin.router)
    app.include_router(admin_stress.router)
    app.include_router(admin_users.router)

    @app.get("/health")
    def health() -> dict[str, str]:
        """Report that the server is up."""
        return {"status": "ok"}

    return app
