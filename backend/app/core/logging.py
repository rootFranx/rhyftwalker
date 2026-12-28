"""Structured logging setup.

Phase 1 provides the logging configuration only. Services introduced in
later phases should call get_logger(__name__) rather than the stdlib
logging.getLogger directly, so log formatting stays consistent as the
codebase grows.
"""
import logging
import sys

from app.core.config import get_settings


def configure_logging() -> None:
    """Configure root logging once, at application startup."""
    settings = get_settings()
    logging.basicConfig(
        level=settings.log_level,
        format="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
        stream=sys.stdout,
    )
    # One line per request would bury everything else once integrations are polled.
    logging.getLogger("httpx").setLevel(logging.WARNING)


def get_logger(name: str) -> logging.Logger:
    return logging.getLogger(name)
