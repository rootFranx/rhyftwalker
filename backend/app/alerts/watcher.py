"""Keeps the alerts of every active operation up to date.

Looks again as soon as anything is logged, and now and then without a cause,
because records also go out of date by themselves. Like the poller, it assumes
a single backend process.
"""
import logging
import threading
import time
import uuid
from collections.abc import Callable

from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.alerts.service import evaluate
from app.models.event import Event
from app.models.operation import Operation, OperationStatus

logger = logging.getLogger(__name__)
_TICK_SECONDS = 0.4
_FULL_PASS_SECONDS = 30.0
#: How long one look may spend on operations in which nothing changed.
_OTHERS_SECONDS = 0.2
#: Events are numbered before they are committed, so one can still turn up
#: behind the newest. This many numbers back are looked at again.
_OVERLAP = 500


class AlertWatcher:
    def __init__(self, sessions: Callable[[], Session]) -> None:
        self._sessions = sessions
        self._stop = threading.Event()
        self._seen: set[int] = set()
        self._newest = 0
        self._last_full = float("-inf")
        self._changed_ones: set[uuid.UUID] = set()
        self._others: set[uuid.UUID] = set()
        self._thread = threading.Thread(target=self._run, name="alert-watcher", daemon=True)

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._thread.join(timeout=5)

    def _run(self) -> None:
        failing = False
        while not self._stop.wait(_TICK_SECONDS):
            try:
                self.tick()
                failing = False
            except SQLAlchemyError:
                if not failing:
                    logger.exception("Alerts cannot be brought up to date; retrying")
                failing = True

    def tick(self) -> None:
        """What changed comes first. The look at everything is spread out, so that nothing waits for it."""
        self._changed_ones |= self._changed()
        if not self._others and time.monotonic() - self._last_full >= _FULL_PASS_SECONDS:
            with self._sessions() as session:
                active = select(Operation.id).where(Operation.status == OperationStatus.ACTIVE)
                self._others = set(session.scalars(active))
            self._last_full = time.monotonic()
        while self._changed_ones:
            # Forgotten only once done: if the database fails, the next look tries again.
            operation_id = next(iter(self._changed_ones))
            self._evaluate(operation_id)
            self._changed_ones.discard(operation_id)
            self._others.discard(operation_id)
        until = time.monotonic() + _OTHERS_SECONDS
        while self._others and time.monotonic() < until:
            self._evaluate(self._others.pop())

    def _evaluate(self, operation_id: uuid.UUID) -> None:
        try:
            with self._sessions() as session:
                evaluate(session, operation_id)
                session.commit()
        except SQLAlchemyError:
            raise
        except Exception:
            # One operation that cannot be judged must not keep the others waiting.
            logger.exception("The alerts of operation %s could not be brought up to date", operation_id)

    def _changed(self) -> set[uuid.UUID]:
        """Operations something was logged about since the last look."""
        with self._sessions() as session:
            if not self._newest:
                # The first pass looks at everything anyway.
                self._newest = session.scalar(select(func.max(Event.id))) or 0
            rows = session.execute(
                select(Event.id, Event.operation_id, Event.event_type).where(Event.id > self._newest - _OVERLAP)
            ).all()
        found = {row.operation_id for row in rows if row.id not in self._seen and not row.event_type.startswith("alert_")}
        self._seen = {row.id for row in rows}
        self._newest = max(self._seen, default=self._newest)
        return found
