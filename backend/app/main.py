"""Application entry point: uvicorn app.main:app"""
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy.exc import IntegrityError, OperationalError

from app import __version__
from app.alerts.watcher import AlertWatcher
from app.api.v1.router import api_router
from app.core.config import get_settings
from app.core.db import SessionLocal
from app.core.guard import RequestGuard
from app.core.logging import configure_logging
from app.discovery.jobs import fail_interrupted_jobs
from app.events.bus import ArchivedOperationError
from app.integrations.poller import IntegrationPoller
from app.maintenance.upgrade import schema_problem

logger = logging.getLogger(__name__)


@asynccontextmanager
async def _background_work(_app: FastAPI) -> AsyncIterator[None]:
    settings = get_settings()
    # Better not to start than to fail one request at a time on a schema mismatch.
    if problem := schema_problem(settings.database_url):
        raise RuntimeError(problem)
    fail_interrupted_jobs(SessionLocal)
    poller = IntegrationPoller(SessionLocal, settings.integrations_dir)
    watcher = AlertWatcher(SessionLocal)
    poller.start()
    watcher.start()
    yield
    watcher.stop()
    poller.stop()


def _conflict(_: Request, error: Exception) -> JSONResponse:
    logger.warning("Refused by a database constraint: %s", error)
    detail = "Something this refers to changed at the same time. Reload and try again."
    return JSONResponse({"detail": detail}, 409)


def _unavailable(_: Request, error: Exception) -> JSONResponse:
    logger.error("Database unavailable: %s", error)
    return JSONResponse({"detail": "The database is not available."}, 503)


def _archived(_: Request, error: Exception) -> JSONResponse:
    return JSONResponse({"detail": str(error)}, 409)


def create_app(*, background: bool = False) -> FastAPI:
    """With background, also polls integrations. Off by default, so that tests
    and scripts never touch the configured database merely by starting."""
    configure_logging()
    settings = get_settings()

    app = FastAPI(
        title=settings.app_name,
        description="Network pivoting intelligence & operations platform.",
        version=__version__,
        lifespan=_background_work if background else None,
        docs_url="/docs" if settings.api_docs else None,
        redoc_url=None,
        openapi_url="/openapi.json" if settings.api_docs else None,
    )
    app.add_exception_handler(ArchivedOperationError, _archived)
    app.add_exception_handler(IntegrityError, _conflict)
    app.add_exception_handler(OperationalError, _unavailable)
    app.include_router(api_router)
    # The interface is served from another port, so it needs to be let in by name.
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=False,
        allow_methods=["GET", "POST", "PATCH", "DELETE"],
        allow_headers=["Authorization", "Content-Type"],
    )
    # Added last, so it runs first.
    app.add_middleware(
        RequestGuard,
        hosts=settings.allowed_hosts,
        origins=settings.cors_origins,
        strict_content=not settings.api_docs,
    )
    return app


app = create_app(background=True)
