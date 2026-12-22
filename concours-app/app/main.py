"""Point d'entrée FastAPI : `uvicorn app.main:app --host 0.0.0.0 --port 8080`."""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles

from . import __version__, config, jobs, scheduler
from .db import init_db
from .routes_api import router as api_router
from .routes_ui import public as ui_public, router as ui_router
from .security import LoginRequired

log = logging.getLogger("concours")


@asynccontextmanager
async def lifespan(app: FastAPI):
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s : %(message)s")
    if not config.api_key():
        log.warning("Aucune clé API disponible (API_KEY vide et génération impossible) : accès refusé.")
    init_db()
    stale = jobs.close_stale_runs()
    if stale:
        log.warning("%d exécution(s) interrompue(s) marquée(s) en erreur", stale)
    app.state.scheduler = scheduler.start() if config.scheduler_enabled() else None
    if app.state.scheduler is None:
        log.info("Planificateur désactivé (SCHEDULER_ENABLED=0)")
    try:
        yield
    finally:
        if app.state.scheduler is not None:
            app.state.scheduler.shutdown(wait=False)


def create_app() -> FastAPI:
    app = FastAPI(title="Concours Tracker", version=__version__, lifespan=lifespan,
                  docs_url=None, redoc_url=None, openapi_url=None)
    app.state.scheduler = None
    # Extension Chrome : origines chrome-extension://<id> ; la clé voyage dans l'en-tête, pas de cookie.
    app.add_middleware(
        CORSMiddleware,
        allow_origin_regex=r"^chrome-extension://.+$",
        allow_methods=["GET", "POST", "PUT", "PATCH", "OPTIONS"],
        allow_headers=["X-API-Key", "Content-Type"],
        expose_headers=["X-Total-Count"],
        allow_credentials=False,
    )

    @app.exception_handler(LoginRequired)
    async def _login_required(request: Request, exc: LoginRequired):
        return RedirectResponse("/login", status_code=303)

    app.mount("/static", StaticFiles(directory=str(Path(__file__).parent / "static")), name="static")
    app.include_router(api_router)
    app.include_router(ui_public)
    app.include_router(ui_router)
    return app


app = create_app()
