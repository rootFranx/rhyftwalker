"""Read-only access to the Event log (audit trail + future Time Machine
substrate)."""
import uuid

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.models.event import Event
from app.schemas.event import EventRead

router = APIRouter(prefix="/events", tags=["events"])


@router.get("", response_model=list[EventRead])
def list_events(
    operation_id: uuid.UUID,
    limit: int = Query(default=100, le=500),
    db: Session = Depends(get_db),
) -> list[EventRead]:
    stmt = (
        select(Event)
        .where(Event.operation_id == operation_id)
        .order_by(Event.id.desc())
        .limit(limit)
    )
    events = db.execute(stmt).scalars().all()
    return [EventRead.model_validate(e) for e in events]
