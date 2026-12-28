"""Keeps every enabled integration up to date.

One scheduling thread and a small pool, so a tool that hangs delays nobody
else. Assumes a single backend process, as the Compose files run.
"""
import logging
import threading
import uuid
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.integrations.service import poll
from app.models.integration import Integration
from app.models.operation import Operation, OperationStatus

logger = logging.getLogger(__name__)
_TICK_SECONDS = 1.0
_WORKERS = 4


def is_due(integration: Integration, now: datetime) -> bool:
    if integration.last_attempt_at is None:
        return True
    return now - integration.last_attempt_at >= timedelta(seconds=integration.interval_seconds)


class IntegrationPoller:
    def __init__(self, sessions: Callable[[], Session], files: Path) -> None:
        self._sessions = sessions
        self._files = files
        self._stop = threading.Event()
        self._busy: set[uuid.UUID] = set()
        self._lock = threading.Lock()
        self._pool = ThreadPoolExecutor(_WORKERS, thread_name_prefix="integration")
        self._thread = threading.Thread(target=self._run, name="integration-poller", daemon=True)

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._thread.join(timeout=5)
        self._pool.shutdown(wait=False, cancel_futures=True)

    def _run(self) -> None:
        failing = False
        while not self._stop.wait(_TICK_SECONDS):
            try:
                self._schedule()
                failing = False
            except SQLAlchemyError:
                # Say it once, not every second, while the database is away.
                if not failing:
                    logger.exception("Integrations cannot be read from the database; retrying")
                failing = True

    def _schedule(self) -> None:
        now = datetime.now(timezone.utc)
        with self._sessions() as session:
            enabled = session.scalars(
                select(Integration)
                .join(Operation, Integration.operation_id == Operation.id)
                .where(Integration.enabled, Operation.status == OperationStatus.ACTIVE)
            ).all()
            due = [item.id for item in enabled if is_due(item, now)]
        for id_ in due:
            with self._lock:
                if id_ in self._busy:
                    continue
                self._busy.add(id_)
            self._pool.submit(self._poll, id_)

    def _poll(self, id_: uuid.UUID) -> None:
        try:
            poll(self._sessions, id_, self._files)
        except Exception:
            logger.exception("Could not record the outcome of integration %s", id_)
        finally:
            with self._lock:
                self._busy.discard(id_)
