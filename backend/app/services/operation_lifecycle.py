"""Archiving, restoring and deleting whole operations.

Archiving keeps everything and makes it read-only. Deleting removes the records
for good, is only possible once archived, and leaves an entry saying so.
"""
import uuid
from typing import Any

from sqlalchemy import func, select, text, true
from sqlalchemy.orm import Session

from app.events.bus import record_event
from app.models.alert import Alert, AlertStatus
from app.models.dependency import Dependency
from app.models.discovery import ACTIVE_JOB_STATUSES, DiscoveryJob, DiscoveryScope
from app.models.event import Event, EventSource
from app.models.host import Host, NetworkInterface
from app.models.integration import Integration
from app.models.network import Network
from app.models.note import Note
from app.models.operation import Operation, OperationStatus
from app.models.provenance import Observation
from app.models.routing import RoutingEntry
from app.models.tunnel import Tunnel


class LifecycleError(Exception):
    """The change is not possible now; the message says why."""


def lock(session: Session, operation: Operation) -> None:
    """Waits for writes in progress, and holds off new ones."""
    session.refresh(operation, with_for_update=True)


def rename(session: Session, operation: Operation, name: str) -> None:
    if operation.name == name:
        return
    previous, operation.name = operation.name, name
    session.flush()
    record_event(
        session,
        operation_id=operation.id,
        event_type="operation_renamed",
        source=EventSource.USER,
        about=operation,
        payload={"name": name, "changes": {"name": name}, "previous": {"name": previous}},
    )


def set_status(session: Session, operation: Operation, status: OperationStatus) -> None:
    if operation.status is status:
        return
    if status is OperationStatus.ARCHIVED and session.scalars(
        select(DiscoveryJob.id).where(
            DiscoveryJob.operation_id == operation.id, DiscoveryJob.status.in_(ACTIVE_JOB_STATUSES)
        )
    ).first():
        raise LifecycleError("A discovery job is running. Stop it before archiving.")
    operation.status = status
    session.flush()
    record_event(
        session,
        operation_id=operation.id,
        event_type="operation_archived" if status is OperationStatus.ARCHIVED else "operation_restored",
        source=EventSource.USER,
        about=operation,
        payload={"name": operation.name},
    )


def contents(session: Session, operation_id: uuid.UUID) -> dict[str, int]:
    """How much an operation holds, by kind."""

    def count(model: Any, *via: Any, where: Any = true()) -> int:
        stmt = select(func.count()).select_from(model)
        for target, condition in via:
            stmt = stmt.join(target, condition)
        owner = via[-1][0] if via else model
        return session.scalar(stmt.where(owner.operation_id == operation_id, where)) or 0

    return {
        "hosts": count(Host),
        "networks": count(Network),
        "interfaces": count(NetworkInterface, (Host, NetworkInterface.host_id == Host.id)),
        "tunnels": count(Tunnel),
        "dependencies": count(Dependency, (Tunnel, Dependency.dependent_tunnel_id == Tunnel.id)),
        "routes": count(RoutingEntry, (Host, RoutingEntry.host_id == Host.id)),
        "observations": count(Observation),
        "notes": count(Note),
        "scopes": count(DiscoveryScope),
        "jobs": count(DiscoveryJob),
        "integrations": count(Integration),
        "alerts": count(Alert, where=Alert.status != AlertStatus.WATCHING.value),
        "events": count(Event),
    }


def delete_operation(session: Session, operation: Operation, *, confirm_name: str, erase_history: bool) -> None:
    if operation.status is not OperationStatus.ARCHIVED:
        raise LifecycleError("Archive this operation before deleting it.")
    if confirm_name != operation.name:
        raise LifecycleError("The name does not match, so nothing was deleted.")
    operation_id = operation.id
    payload: dict[str, Any] = {
        "removed": contents(session, operation_id),
        "history_kept": not erase_history,
    }
    if erase_history:
        # Lets the append-only guard pass for this operation, in this transaction.
        session.execute(
            text("SELECT set_config('rhyftwalker.erase_history', :id, true)"), {"id": str(operation_id)}
        )
        session.execute(text("DELETE FROM events WHERE operation_id = :id"), {"id": operation_id})
        session.execute(text("SELECT set_config('rhyftwalker.erase_history', '', true)"))
    else:
        # Often a client's name, so it is only kept with the rest of the history.
        payload["name"] = operation.name
    record_event(
        session,
        operation_id=operation_id,
        event_type="operation_deleted",
        source=EventSource.USER,
        about=operation,
        payload=payload,
    )
    # Every table that belongs to an operation is declared ON DELETE CASCADE.
    session.execute(text("DELETE FROM operations WHERE id = :id"), {"id": operation_id})
    session.expunge_all()
