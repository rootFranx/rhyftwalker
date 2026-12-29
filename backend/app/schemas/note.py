import uuid
from datetime import datetime
from typing import Annotated, Optional

from pydantic import BaseModel, ConfigDict, StringConstraints

from app.models.provenance import EntityType

Body = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=10_000)]


class NoteCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    entity_type: EntityType
    entity_id: uuid.UUID
    body: Body


class NoteUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    body: Body


class NoteRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    operation_id: uuid.UUID
    entity_type: EntityType
    entity_id: uuid.UUID
    body: str
    author: Optional[str]
    created_at: datetime
    edited_at: Optional[datetime]
