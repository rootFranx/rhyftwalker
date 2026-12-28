"""Application entry point.

Run locally with: uvicorn app.main:app --reload
"""
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy.exc import SQLAlchemyError

from app.api.v1.router import api_router
from app.core.config import get_settings
from app.core.db import SessionLocal
from app.core.logging import configure_logging
from app.discovery.jobs import fail_interrupted_jobs
from app.integrations.poller import IntegrationPoller

logger = logging.getLogger(__name__)


@asynccontextmanager
async def _background_work(_app: FastAPI) -> AsyncIterator[None]:
    try:
        fail_interrupted_jobs(SessionLocal)
    except SQLAlchemyError:
        # The API still starts, so /health can answer and the cause can be read.
        logger.exception("Could not tidy up interrupted discovery jobs; is the database migrated?")
    poller = IntegrationPoller(SessionLocal, get_settings().integrations_dir)
    poller.start()
    yield
    poller.stop()


def create_app(*, background: bool = False) -> FastAPI:
    """With background, also polls integrations. Off by default, so that tests
    and scripts never touch the configured database merely by starting."""
    configure_logging()
    settings = get_settings()

    app = FastAPI(
        title=settings.app_name,
        description="Network pivoting intelligence & operations platform.",
        version="0.1.0",
        lifespan=_background_work if background else None,
    )
    # CORS: the frontend is a separate origin (4173/5173) regardless of
    # which host port the backend itself is published on -- see
    # docs/development/PHASE_2_LOG.md for the Windows port-mapping note.
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.include_router(api_router)
    return app


app = create_app(background=True)
