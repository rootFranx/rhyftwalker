import uuid
from datetime import datetime
from typing import Annotated, Any, Optional

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from app.models.operation import OperationStatus

Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=255)]


class OperationCreate(BaseModel):
    name: Name
    scope_definition: dict[str, Any] = Field(default_factory=dict)


class OperationUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: Optional[Name] = None
    #: "archived" makes it read-only and stops its tools being checked; "active" undoes that.
    status: Optional[OperationStatus] = None


class OperationDelete(BaseModel):
    model_config = ConfigDict(extra="forbid")

    confirm_name: str
    #: Also erase its event history, leaving only the fact and time of deletion.
    erase_history: bool = False


class OperationRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    status: OperationStatus
    scope_definition: dict[str, Any]
    created_at: datetime


class DeletedOperationRead(BaseModel):
    operation_id: uuid.UUID
    #: Null when its history was erased with it.
    name: Optional[str]
    deleted_at: datetime
    deleted_by: Optional[str]
    history_kept: bool
    removed: dict[str, int]
