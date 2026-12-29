"""Tunnel CRUD and deterministic state reporting."""
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.v1.validation import apply_changes, require_in_operation, require_operation, visible
from app.core.db import get_db
from app.events.bus import record_event
from app.ingest.reconcile import snapshot_of
from app.ingest.review import confirm_present_fields
from app.models.event import EventSource
from app.models.host import Host
from app.models.provenance import Observation
from app.repositories.tunnel import TunnelRepository
from app.schemas.tunnel import TunnelCreate, TunnelRead, TunnelStateReport, TunnelUpdate
from app.services.tunnel_state_service import TunnelNotFoundError, apply_tunnel_state_report

router = APIRouter(prefix="/tunnels", tags=["tunnels"])

# A report dated ahead of now would make every genuine later report stale.
_MAX_CLOCK_SKEW = timedelta(minutes=5)


def _require_distinct_hosts(source_host_id: uuid.UUID, target_host_id: uuid.UUID | None) -> None:
    if source_host_id == target_host_id:
        raise HTTPException(status_code=422, detail="A tunnel cannot target its own source host")


@router.post("", response_model=TunnelRead, status_code=201)
def create_tunnel(payload: TunnelCreate, db: Session = Depends(get_db, scope="function")) -> TunnelRead:
    require_operation(db, payload.operation_id)
    require_in_operation(db, Host, payload.source_host_id, payload.operation_id, "Source host")
    if payload.target_host_id is not None:
        require_in_operation(db, Host, payload.target_host_id, payload.operation_id, "Target host")
    _require_distinct_hosts(payload.source_host_id, payload.target_host_id)
    repo = TunnelRepository(db)
    tunnel = repo.create(**payload.model_dump())
    confirm_present_fields(tunnel)
    record_event(
        db,
        operation_id=tunnel.operation_id,
        event_type="tunnel_declared",
        source=EventSource.USER,
        about=tunnel,
        payload={
            "tunnel_id": str(tunnel.id),
            "technology": tunnel.technology.value,
            "record": snapshot_of(tunnel),
        },
    )
    return TunnelRead.model_validate(tunnel)


@router.get("", response_model=list[TunnelRead])
def list_tunnels(
    operation_id: uuid.UUID, include_rejected: bool = False, db: Session = Depends(get_db, scope="function")
) -> list[TunnelRead]:
    tunnels = visible(TunnelRepository(db).list(operation_id=operation_id), include_rejected)
    return [TunnelRead.model_validate(t) for t in tunnels]


@router.get("/{tunnel_id}", response_model=TunnelRead)
def get_tunnel(tunnel_id: uuid.UUID, db: Session = Depends(get_db, scope="function")) -> TunnelRead:
    tunnel = TunnelRepository(db).get(tunnel_id)
    if tunnel is None:
        raise HTTPException(status_code=404, detail="Tunnel not found")
    return TunnelRead.model_validate(tunnel)


@router.patch("/{tunnel_id}", response_model=TunnelRead)
def update_tunnel(
    tunnel_id: uuid.UUID, payload: TunnelUpdate, db: Session = Depends(get_db, scope="function")
) -> TunnelRead:
    tunnel = TunnelRepository(db).get(tunnel_id)
    if tunnel is None:
        raise HTTPException(status_code=404, detail="Tunnel not found")
    changes = payload.model_dump(exclude_unset=True)
    for name, label in (("source_host_id", "Source host"), ("target_host_id", "Target host")):
        if changes.get(name) is not None:
            require_in_operation(db, Host, changes[name], tunnel.operation_id, label)
    _require_distinct_hosts(
        changes.get("source_host_id", tunnel.source_host_id), changes.get("target_host_id", tunnel.target_host_id)
    )
    if changes.get("technology", tunnel.technology) is not tunnel.technology:
        reported_by = db.scalars(select(Observation.source_name).where(Observation.entity_id == tunnel.id)).first()
        if reported_by is not None:
            raise HTTPException(status_code=409, detail=f"{reported_by} reported this tunnel, so its technology is known.")
    changed = apply_changes(tunnel, changes)
    if changed:
        record_event(
            db,
            operation_id=tunnel.operation_id,
            event_type="tunnel_updated",
            source=EventSource.USER,
            about=tunnel,
            payload={"tunnel_id": str(tunnel.id), **changed},
        )
    return TunnelRead.model_validate(tunnel)


@router.patch("/{tunnel_id}/state")
def report_tunnel_state(
    tunnel_id: uuid.UUID, payload: TunnelStateReport, db: Session = Depends(get_db, scope="function")
) -> dict[str, Any]:
    """Report an observed/declared tunnel state.

    A report older than the state currently recorded is logged and not
    applied -- see app.services.tunnel_state_service.
    """
    now = datetime.now(timezone.utc)
    if payload.occurred_at is not None and payload.occurred_at > now + _MAX_CLOCK_SKEW:
        raise HTTPException(status_code=422, detail="occurred_at is in the future")
    try:
        result = apply_tunnel_state_report(
            db,
            tunnel_id=tunnel_id,
            reported_state=payload.state,
            source=EventSource.USER,
            occurred_at=payload.occurred_at or now,
            reporter=payload.reporter,
        )
    except TunnelNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return result
