import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict

from app.models.event import EventSource


class EventRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    operation_id: uuid.UUID
    event_type: str
    payload: dict[str, Any]
    source: EventSource
    actor: str | None
    entity_type: str | None
    entity_id: uuid.UUID | None
    occurred_at: datetime
    ingested_at: datetime
