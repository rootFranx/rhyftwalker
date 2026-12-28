import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from app.models.operation import OperationStatus


class OperationCreate(BaseModel):
    name: str
    scope_definition: dict = Field(default_factory=dict)


class OperationRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    status: OperationStatus
    scope_definition: dict
    created_at: datetime
