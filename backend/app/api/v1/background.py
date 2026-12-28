"""Dependencies for endpoints that start work outliving the request."""
from collections.abc import Callable
from pathlib import Path

from fastapi import Depends
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.db import SessionLocal
from app.discovery.jobs import JobRunner


def get_session_factory() -> Callable[[], Session]:
    return SessionLocal


def get_job_runner(sessions: Callable[[], Session] = Depends(get_session_factory)) -> JobRunner:
    return JobRunner(sessions)


def get_integration_files() -> Path:
    return get_settings().integrations_dir
