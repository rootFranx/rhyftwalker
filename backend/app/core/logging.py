"""Logging setup."""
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
