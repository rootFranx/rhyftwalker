"""The one way anything is written to the event log.

Every change to an operation is logged in the same transaction as the change,
so this is also where an archived operation refuses to be changed.
"""
import uuid
from datetime import datetime, timezone
from typing import Any, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.base import Base
from app.models.event import Event, EventSource
from app.models.operation import Operation, OperationStatus

#: Set on a request's session once its caller is known. See app.api.v1.access.
ACTOR = "actor"
#: What each kind of record is called in the log.
ENTITY_TYPES = {
    "Operation": "operation",
    "Host": "host",
    "Network": "network",
    "NetworkInterface": "interface",
    "Tunnel": "tunnel",
    "RoutingEntry": "route",
    "Dependency": "dependency",
    "DiscoveryScope": "scope",
    "DiscoveryJob": "job",
    "Integration": "integration",
    "Alert": "alert",
}
_ALLOWED_WHILE_ARCHIVED = {"operation_archived", "operation_restored", "operation_deleted"}


class ArchivedOperationError(Exception):
    def __init__(self) -> None:
        super().__init__("This operation is archived. Restore it before changing anything in it.")


def require_active(session: Session, operation_id: uuid.UUID) -> None:
    """Holds the operation active until the transaction ends."""
    status = session.execute(
        select(Operation.status).where(Operation.id == operation_id).with_for_update(read=True)
    ).scalar_one_or_none()
    if status is OperationStatus.ARCHIVED:
        raise ArchivedOperationError


def record_event(
    session: Session,
    *,
    operation_id: uuid.UUID,
    event_type: str,
    payload: dict[str, Any],
    source: EventSource,
    about: Base,
    occurred_at: Optional[datetime] = None,
) -> Event:
    """Append one event about one record. The caller owns the transaction."""
    if event_type not in _ALLOWED_WHILE_ARCHIVED:
        require_active(session, operation_id)
    event = Event(
        operation_id=operation_id,
        event_type=event_type,
        payload=payload,
        source=source,
        actor=session.info.get(ACTOR),
        entity_type=ENTITY_TYPES[type(about).__name__],
        entity_id=getattr(about, "id"),
        occurred_at=occurred_at or datetime.now(timezone.utc),
    )
    session.add(event)
    # Sessions here run with autoflush off, and callers read the log back.
    session.flush()
    return event
