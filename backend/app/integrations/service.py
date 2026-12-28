"""Polls one integration and records the outcome.

A tool that stops answering is a fact about the tool, not about its tunnels.
Its tunnels keep their last state through a brief failure; after several in a
row they become unknown, because nothing vouches for them any longer. They are
never reported as disconnected on that account, and never left as connected.
"""
import logging
import uuid
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.events.bus import ArchivedOperationError, record_event, require_active
from app.ingest.reconcile import MODELS, reconcile, source_lost
from app.ingest.records import Source
from app.integrations import chisel, ligolo
from app.integrations.base import AdapterContext, AdapterError, AdapterResult
from app.models.event import EventSource
from app.models.integration import Integration, IntegrationKind, IntegrationStatus
from app.models.provenance import Observation, SourceKind

logger = logging.getLogger(__name__)

#: Failed checks in a row before its tunnels are set to unknown.
FAILURES_UNTIL_OFFLINE = 3
ADAPTERS: dict[IntegrationKind, Callable[[AdapterContext, datetime], AdapterResult]] = {
    IntegrationKind.LIGOLO: ligolo.read,
    IntegrationKind.CHISEL: chisel.read,
}


def source_of(integration: Integration) -> Source:
    return Source(SourceKind(integration.kind.value), str(integration.id), integration.name)


def record_integration_event(
    session: Session, integration: Integration, event_type: str, source: EventSource, **payload: object
) -> None:
    record_event(
        session,
        operation_id=integration.operation_id,
        event_type=event_type,
        source=source,
        about=integration,
        payload={
            "integration_id": str(integration.id),
            "kind": integration.kind.value,
            "name": integration.name,
            **payload,
        },
    )


def poll(
    sessions: Callable[[], Session],
    integration_id: uuid.UUID,
    files: Path,
    transport: Optional[httpx.BaseTransport] = None,
) -> None:
    """Never raises: whatever goes wrong is recorded on the integration."""
    with sessions() as session:
        integration = session.get(Integration, integration_id)
        if integration is None or not integration.enabled or _archived(session, integration):
            return
        context = AdapterContext(
            integration_id=integration.id,
            source=source_of(integration),
            host_id=integration.host_id,
            config=dict(integration.config),
            files=files,
            transport=transport,
        )
        adapter = ADAPTERS[integration.kind]

    # Nothing is held open in the database while waiting for the tool.
    now = datetime.now(timezone.utc)
    result: Optional[AdapterResult] = None
    problem: Optional[str] = None
    try:
        result = adapter(context, now)
    except AdapterError as error:
        problem = str(error)
    except Exception as error:
        logger.exception("Integration %s failed", integration_id)
        problem = f"Unexpected {type(error).__name__}. The backend log has the details."

    if result is not None:
        try:
            with sessions() as session:
                if (integration := _still_current(session, context)) is not None:
                    _succeeded(session, integration, result, now)
                    session.commit()
            return
        except Exception as error:
            logger.exception("Could not record what integration %s reported", integration_id)
            problem = f"Its report could not be recorded ({type(error).__name__}). See the backend log."
    with sessions() as session:
        if (integration := _still_current(session, context)) is not None:
            _failed(session, integration, problem or "Unknown failure", now)
            session.commit()


def _archived(session: Session, integration: Integration) -> bool:
    try:
        require_active(session, integration.operation_id)
    except ArchivedOperationError:
        return True
    return False


def _still_current(session: Session, context: AdapterContext) -> Optional[Integration]:
    """None if it was edited, switched off or removed while the tool was being read."""
    integration = session.scalars(
        select(Integration).where(Integration.id == context.integration_id).with_for_update()
    ).one_or_none()
    if integration is None or not integration.enabled or _archived(session, integration):
        return None
    unchanged = integration.config == context.config and integration.host_id == context.host_id
    return integration if unchanged else None


def _succeeded(session: Session, integration: Integration, result: AdapterResult, now: datetime) -> None:
    before = integration.status
    counts = reconcile(session, integration.operation_id, result.snapshot)
    integration.status = IntegrationStatus.ONLINE
    integration.consecutive_failures = 0
    integration.last_attempt_at = integration.last_success_at = now
    integration.last_error = None
    integration.tool_version = result.tool_version
    integration.warnings = [*result.warnings, *result.snapshot.warnings]
    if before is not IntegrationStatus.ONLINE:
        record_integration_event(
            session, integration, "integration_online", EventSource.SYSTEM, result=counts
        )


def _failed(session: Session, integration: Integration, problem: str, now: datetime) -> None:
    integration.last_attempt_at = now
    integration.consecutive_failures += 1
    first = integration.last_error is None
    integration.last_error = problem
    if integration.consecutive_failures < FAILURES_UNTIL_OFFLINE:
        integration.status = IntegrationStatus.FAILING
        if first:
            record_integration_event(
                session, integration, "integration_failed", EventSource.SYSTEM, error=problem
            )
    elif integration.status is not IntegrationStatus.OFFLINE:
        integration.status = IntegrationStatus.OFFLINE
        affected = source_lost(session, integration.operation_id, source_of(integration), now)
        record_integration_event(
            session, integration, "integration_offline", EventSource.SYSTEM,
            error=problem, tunnels_set_to_unknown=affected,
        )  # fmt: skip


def retire(session: Session, integration: Integration, *, forget: bool) -> None:
    """Switched off or removed: nothing vouches for its tunnels any more."""
    now = datetime.now(timezone.utc)
    source = source_of(integration)
    source_lost(session, integration.operation_id, source, now)
    if not forget:
        return
    own = session.scalars(
        select(Observation).where(
            Observation.source_kind == source.kind,
            Observation.source_ref == source.ref,
            Observation.missing_since.is_(None),
        )
    ).all()
    for item in own:
        item.missing_since = now
    session.flush()
    live = set(
        session.scalars(
            select(Observation.entity_id).where(
                Observation.entity_id.in_({item.entity_id for item in own}),
                Observation.missing_since.is_(None),
            )
        )
    )
    for item in own:
        entity = session.get(MODELS[item.entity_type], item.entity_id)
        if entity is not None and entity.id not in live and entity.stale_since is None:
            entity.stale_since = now
