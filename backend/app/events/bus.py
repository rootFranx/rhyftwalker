"""Minimal domain event recording.

Phase 2 keeps this intentionally small: one function that appends an
Event row. The pub/sub behaviour described in Section 2 of the
architecture review (broadcasting to a WebSocket gateway) is a Phase 6
deliverable -- nothing subscribes to these events yet; they exist for
the audit trail and for later replay.
"""
import uuid
from datetime import datetime, timezone
from typing import Any, Optional

from sqlalchemy.orm import Session

from app.models.event import Event, EventSource


def record_event(
    session: Session,
    *,
    operation_id: uuid.UUID,
    event_type: str,
    payload: dict[str, Any],
    source: EventSource,
    occurred_at: Optional[datetime] = None,
) -> Event:
    """Append one Event row. Does not commit -- the caller controls the
    transaction boundary, so this can be grouped with the state change it
    describes."""
    event = Event(
        operation_id=operation_id,
        event_type=event_type,
        payload=payload,
        source=source,
        occurred_at=occurred_at or datetime.now(timezone.utc),
    )
    session.add(event)
    # Both the production session (app.core.db) and the test session
    # (tests.conftest) run with autoflush=False, and CRUDRepository.create()
    # already flushes after add() -- this call was the one place that
    # didn't, so a newly recorded Event stayed pending and invisible to a
    # same-session SELECT until something else happened to flush it.
    # Flushing (not committing) keeps the caller in control of the
    # transaction boundary while fixing that visibility gap.
    session.flush()
    return event
