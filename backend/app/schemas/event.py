import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict

from app.models.event import EventSource


class EventRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    operation_id: uuid.UUID
    event_type: str
    payload: dict
    source: EventSource
    occurred_at: datetime
    ingested_at: datetime
