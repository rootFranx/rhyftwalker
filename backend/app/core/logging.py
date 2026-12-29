"""Logging setup."""
import logging
import sys

from app.core.config import get_settings


class _WithoutQuery(logging.Filter):
    """What was searched for stays out of the access log: it names hosts and addresses."""

    def filter(self, record: logging.LogRecord) -> bool:
        # uvicorn: client, method, path with query, HTTP version, status
        if isinstance(record.args, tuple) and len(record.args) == 5 and isinstance(record.args[2], str):
            client, method, path, version, status = record.args
            record.args = (client, method, str(path).partition("?")[0], version, status)
        return True


_without_query = _WithoutQuery()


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
    # The same filter every time, so it is only added once.
    logging.getLogger("uvicorn.access").addFilter(_without_query)
