import uuid
from datetime import datetime
from typing import Any, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field

from app.models.alert import AlertKind, AlertStatus
from app.schemas.action import Action

Severity = Literal["critical", "warning", "notice"]


class AlertRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    operation_id: uuid.UUID
    kind: AlertKind
    subject_type: str
    subject_id: uuid.UUID
    status: AlertStatus
    severity: Severity
    summary: str
    detail: dict[str, Any]
    occurrences: int
    first_raised_at: datetime
    raised_at: datetime
    ended_at: Optional[datetime]
    acknowledged_at: Optional[datetime]
    acknowledged_by: Optional[str]


class AlertCount(BaseModel):
    operation_id: uuid.UUID
    active: int
    unacknowledged: int


class SeenAlert(BaseModel):
    id: uuid.UUID
    #: Which time it was raised. One raised again since was not seen.
    occurrence: int = Field(ge=1)


class AcknowledgeRequest(BaseModel):
    operation_id: uuid.UUID
    alerts: list[SeenAlert] = Field(min_length=1, max_length=500)


class Subject(BaseModel):
    type: str
    id: uuid.UUID
    name: str


class AttentionItem(BaseModel):
    """Something to deal with, why, and how."""

    key: str
    kind: str
    severity: Severity
    title: str
    #: What is known about it, most useful first.
    context: list[str]
    since: Optional[datetime]
    subject: Optional[Subject]
    #: The alert behind it, if there is one: it can then be acknowledged.
    alert: Optional[AlertRead]
    actions: list[Action]
