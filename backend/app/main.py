"""Application entry point.

Run locally with: uvicorn app.main:app --reload
"""
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.v1.router import api_router
from app.core.config import get_settings
from app.core.logging import configure_logging


def create_app() -> FastAPI:
    configure_logging()
    settings = get_settings()

    app = FastAPI(
        title=settings.app_name,
        description="Network pivoting intelligence & operations platform.",
        version="0.1.0",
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


app = create_app()
