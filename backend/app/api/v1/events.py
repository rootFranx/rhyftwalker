"""Reading the event log: a page of it, a search of all of it, and what is new as it happens."""
import uuid
from collections.abc import Callable

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from pydantic import AwareDatetime, BaseModel
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.api.v1.access import require_access
from app.api.v1.background import get_session_factory
from app.core.db import get_db
from app.events.feed import Feed, Seats, stream
from app.events.search import EventFilter
from app.models.access import AccessGrant
from app.models.event import Event, EventSource
from app.models.operation import Operation
from app.schemas.event import EventRead

router = APIRouter(prefix="/events", tags=["events"])
_seats = Seats()


def _filter(
    operation_id: uuid.UUID,
    q: str = Query(default="", max_length=200, description="Words to look for in every event, its records and its names."),
    event_type: list[str] = Query(default=[], max_length=64),
    source: EventSource | None = None,
    record_id: uuid.UUID | None = Query(
        default=None, description="Return only events that mention this record, even if it is gone."
    ),
    since: AwareDatetime | None = None,
    until: AwareDatetime | None = Query(default=None, description="Up to, but not including."),
    not_applied: bool = Query(default=False, description="Only state reports that were logged and not applied."),
) -> EventFilter:
    if "\0" in q:
        raise HTTPException(status_code=422, detail="Enter text to search for.")
    return EventFilter(operation_id, q, event_type, source, record_id, since, until, not_applied)


@router.get("", response_model=list[EventRead])
def list_events(
    wanted: EventFilter = Depends(_filter),
    limit: int = Query(default=100, ge=1, le=500),
    before_id: int | None = Query(
        default=None, ge=1, description="Return only events older than this event id."
    ),
    db: Session = Depends(get_db, scope="function"),
) -> list[EventRead]:
    """Newest first, out of the whole log. Also answers for an operation that has
    been deleted, if its history was kept."""
    stmt = wanted.select(Event)
    if before_id is not None:
        stmt = stmt.where(Event.id < before_id)
    events = db.scalars(stmt.order_by(Event.id.desc()).limit(limit)).all()
    return [EventRead.model_validate(e) for e in events]


class EventCount(BaseModel):
    total: int


@router.get("/count", response_model=EventCount)
def count_events(
    wanted: EventFilter = Depends(_filter), db: Session = Depends(get_db, scope="function")
) -> EventCount:
    """How many events there are in all that fit."""
    return EventCount(total=db.scalar(wanted.select(func.count())) or 0)


@router.get("/stream", response_class=StreamingResponse)
def stream_events(
    operation_id: uuid.UUID,
    after: int | None = Query(default=None, ge=0, description="The last event id received. Continues right after it."),
    grant: AccessGrant = Depends(require_access),
    db: Session = Depends(get_db, scope="function"),
    sessions: Callable[[], Session] = Depends(get_session_factory),
) -> StreamingResponse:
    """New events as server-sent events, each exactly once and in order.

    The session goes in the usual header, which the browser's EventSource cannot
    send, so the interface reads this with fetch. See app.events.feed.
    """
    if db.get(Operation, operation_id) is None:
        raise HTTPException(status_code=404, detail="Operation not found")
    messages = _seats.using_one(stream(Feed(sessions, operation_id, grant.id, after)))
    return StreamingResponse(messages, media_type="text/event-stream")
