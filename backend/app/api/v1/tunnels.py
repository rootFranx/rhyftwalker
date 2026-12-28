"""Tunnel CRUD and deterministic state reporting."""
import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.events.bus import record_event
from app.models.event import EventSource
from app.repositories.tunnel import TunnelRepository
from app.schemas.tunnel import TunnelCreate, TunnelRead, TunnelStateReport
from app.services.tunnel_state_service import TunnelNotFoundError, apply_tunnel_state_report

router = APIRouter(prefix="/tunnels", tags=["tunnels"])


@router.post("", response_model=TunnelRead, status_code=201)
def create_tunnel(payload: TunnelCreate, db: Session = Depends(get_db)) -> TunnelRead:
    repo = TunnelRepository(db)
    tunnel = repo.create(**payload.model_dump())
    record_event(
        db,
        operation_id=tunnel.operation_id,
        event_type="tunnel_declared",
        source=EventSource.USER,
        payload={"tunnel_id": str(tunnel.id), "technology": tunnel.technology.value},
    )
    return TunnelRead.model_validate(tunnel)


@router.get("", response_model=list[TunnelRead])
def list_tunnels(operation_id: uuid.UUID, db: Session = Depends(get_db)) -> list[TunnelRead]:
    repo = TunnelRepository(db)
    return [TunnelRead.model_validate(t) for t in repo.list(operation_id=operation_id)]


@router.patch("/{tunnel_id}/state")
def report_tunnel_state(
    tunnel_id: uuid.UUID, payload: TunnelStateReport, db: Session = Depends(get_db)
) -> dict:
    """Report an observed/declared tunnel state.

    Deterministic by design (decision 3 of your Phase 0 approval): a
    report older than the state currently recorded is never silently
    applied -- see app.services.tunnel_state_service.
    """
    try:
        result = apply_tunnel_state_report(
            db,
            tunnel_id=tunnel_id,
            reported_state=payload.state,
            source=payload.source,
            occurred_at=payload.occurred_at or datetime.now(timezone.utc),
            reporter=payload.reporter,
        )
    except TunnelNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return result
