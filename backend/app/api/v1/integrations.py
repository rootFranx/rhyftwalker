"""Connections to running tunnelling tools."""
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.v1.background import get_integration_files, get_session_factory
from app.api.v1.validation import require_in_operation, require_operation
from app.core.db import get_db
from app.events.bus import require_active
from app.integrations.service import poll, record_integration_event, retire
from app.models.event import EventSource
from app.models.host import Host
from app.models.integration import Integration, IntegrationKind, IntegrationStatus
from app.schemas.integration import (
    CONFIG_SHAPES,
    IntegrationCreate,
    IntegrationRead,
    IntegrationUpdate,
)

router = APIRouter(prefix="/integrations", tags=["integrations"])


def _config(kind: IntegrationKind, values: dict[str, Any]) -> dict[str, Any]:
    try:
        return CONFIG_SHAPES[kind].model_validate(values).model_dump()
    except ValidationError as error:
        first = error.errors()[0]
        field = ".".join(str(part) for part in first["loc"]).replace("_", " ")
        reason = first["msg"].removeprefix("Value error, ")
        raise HTTPException(status_code=422, detail=f"{field}: {reason}") from error


def _get(db: Session, integration_id: uuid.UUID) -> Integration:
    integration = db.get(Integration, integration_id)
    if integration is None:
        raise HTTPException(status_code=404, detail="Integration not found")
    return integration


@router.get("", response_model=list[IntegrationRead])
def list_integrations(operation_id: uuid.UUID, db: Session = Depends(get_db, scope="function")) -> list[IntegrationRead]:
    items = db.scalars(
        select(Integration)
        .where(Integration.operation_id == operation_id)
        .order_by(Integration.created_at, Integration.id)
    )
    return [IntegrationRead.model_validate(item) for item in items]


@router.get("/files", response_model=list[str])
def list_files(files: Path = Depends(get_integration_files)) -> list[str]:
    """Names, not contents, of the files an integration can refer to."""
    if not files.is_dir():
        return []
    return sorted(p.name for p in files.iterdir() if p.is_file() and not p.name.startswith(".") and p.name != "README.md")


@router.post("", response_model=IntegrationRead, status_code=201)
def create_integration(payload: IntegrationCreate, db: Session = Depends(get_db, scope="function")) -> IntegrationRead:
    require_operation(db, payload.operation_id)
    require_in_operation(db, Host, payload.host_id, payload.operation_id, "Host")
    integration = Integration(
        **payload.model_dump(exclude={"config"}), config=_config(payload.kind, payload.config)
    )
    db.add(integration)
    db.flush()
    record_integration_event(db, integration, "integration_added", EventSource.USER)
    return IntegrationRead.model_validate(integration)


@router.patch("/{integration_id}", response_model=IntegrationRead)
def update_integration(
    integration_id: uuid.UUID, payload: IntegrationUpdate, db: Session = Depends(get_db, scope="function")
) -> IntegrationRead:
    integration = _get(db, integration_id)
    changes = payload.model_dump(exclude_none=True)
    if "config" in changes:
        changes["config"] = _config(integration.kind, changes["config"])
    if "host_id" in changes:
        require_in_operation(db, Host, changes["host_id"], integration.operation_id, "Host")
    changed = {k: v for k, v in changes.items() if getattr(integration, k) != v}
    if not changed:
        return IntegrationRead.model_validate(integration)
    if changed.get("enabled") is False:
        retire(db, integration, forget=False)
        integration.status = IntegrationStatus.DISABLED
    elif integration.enabled or changed.get("enabled"):
        integration.status = IntegrationStatus.PENDING
        integration.consecutive_failures = 0
        integration.last_error = None
        integration.last_attempt_at = None
    for key, value in changed.items():
        setattr(integration, key, value)
    db.flush()
    record_integration_event(
        db, integration, "integration_updated", EventSource.USER,
        changes=sorted(changed), enabled=integration.enabled,
    )  # fmt: skip
    return IntegrationRead.model_validate(integration)


@router.delete("/{integration_id}", status_code=204)
def delete_integration(integration_id: uuid.UUID, db: Session = Depends(get_db, scope="function")) -> None:
    """Its hosts and tunnels stay recorded, marked stale, with connected ones unknown."""
    integration = _get(db, integration_id)
    retire(db, integration, forget=True)
    record_integration_event(db, integration, "integration_removed", EventSource.USER)
    db.delete(integration)
    db.flush()


@router.post("/{integration_id}/check", response_model=IntegrationRead)
def check_integration(
    integration_id: uuid.UUID,
    db: Session = Depends(get_db, scope="function"),
    sessions: Callable[[], Session] = Depends(get_session_factory),
    files: Path = Depends(get_integration_files),
) -> IntegrationRead:
    """Read the tool now instead of waiting for the next scheduled check."""
    integration = _get(db, integration_id)
    if not integration.enabled:
        raise HTTPException(status_code=409, detail="This integration is switched off")
    require_active(db, integration.operation_id)
    # poll() uses its own sessions, so this one must not hold a stale snapshot.
    db.commit()
    poll(sessions, integration_id, files)
    db.refresh(integration)
    return IntegrationRead.model_validate(integration)
