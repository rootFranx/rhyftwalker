"""Read-only access to the event log."""
import uuid

from fastapi import APIRouter, Depends, Query
from sqlalchemy import Text, cast, or_, select
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.models.event import Event
from app.schemas.event import EventRead

router = APIRouter(prefix="/events", tags=["events"])


@router.get("", response_model=list[EventRead])
def list_events(
    operation_id: uuid.UUID,
    limit: int = Query(default=100, ge=1, le=500),
    before_id: int | None = Query(
        default=None, ge=1, description="Return only events older than this event id."
    ),
    record_id: uuid.UUID | None = Query(
        default=None, description="Return only events that mention this record, even if it is gone."
    ),
    db: Session = Depends(get_db, scope="function"),
) -> list[EventRead]:
    """Also answers for an operation that has been deleted, if its history was kept."""
    stmt = select(Event).where(Event.operation_id == operation_id)
    if record_id is not None:
        # Events older than entity_id name their record in the payload only.
        stmt = stmt.where(
            or_(Event.entity_id == record_id, cast(Event.payload, Text).contains(str(record_id)))
        )
    if before_id is not None:
        stmt = stmt.where(Event.id < before_id)
    stmt = stmt.order_by(Event.id.desc()).limit(limit)
    events = db.execute(stmt).scalars().all()
    return [EventRead.model_validate(e) for e in events]
