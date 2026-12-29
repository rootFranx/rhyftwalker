import uuid
from datetime import date, datetime
from typing import Annotated, Any, Optional

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, StringConstraints

from app.discovery.engagement import ScopeStanding, Window, canonical_range
from app.models.operation import OperationStatus

Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=255)]


def _empty_is_none(value: str) -> Optional[str]:
    return value or None


Short = Annotated[
    Optional[Annotated[str, StringConstraints(strip_whitespace=True, max_length=255), AfterValidator(_empty_is_none)]],
    Field(default=None),
]
Long = Annotated[
    Optional[Annotated[str, StringConstraints(strip_whitespace=True, max_length=20_000), AfterValidator(_empty_is_none)]],
    Field(default=None),
]


def _ranges(values: list[str]) -> list[str]:
    return list(dict.fromkeys(canonical_range(value) for value in values))


Ranges = Annotated[list[str], Field(default_factory=list, max_length=256), AfterValidator(_ranges)]


class Engagement(BaseModel):
    """What the work is, for whom, and what it may touch."""

    client: Short
    reference: Short
    description: Long
    starts_on: Optional[date] = None
    ends_on: Optional[date] = None
    rules_of_engagement: Long
    notes: Long
    #: What may be scanned at all. Empty limits nothing.
    included_ranges: Ranges
    #: What is never contacted, whatever else is allowed.
    excluded_ranges: Ranges


class OperationCreate(Engagement):
    name: Name
    scope_definition: dict[str, Any] = Field(default_factory=dict)


class OperationUpdate(Engagement):
    """Only what is sent is changed."""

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
    client: Optional[str]
    reference: Optional[str]
    description: Optional[str]
    starts_on: Optional[date]
    ends_on: Optional[date]
    rules_of_engagement: Optional[str]
    notes: Optional[str]
    included_ranges: list[str]
    excluded_ranges: list[str]
    created_at: datetime


class DeletedOperationRead(BaseModel):
    operation_id: uuid.UUID
    #: Null when its history was erased with it.
    name: Optional[str]
    deleted_at: datetime
    deleted_by: Optional[str]
    history_kept: bool
    removed: dict[str, int]


class ScopeItem(BaseModel):
    """A record that is not simply inside the engagement."""

    id: uuid.UUID
    standing: ScopeStanding


class ScopeReport(BaseModel):
    window: Window
    networks: list[ScopeItem]
    hosts: list[ScopeItem]
    #: Ranges authorised for scanning.
    scan_ranges: list[ScopeItem]


class ScopeCheck(BaseModel):
    standing: ScopeStanding
    window: Window
    #: Whether a scan of it would start now.
    allowed: bool
    #: Why not.
    detail: Optional[str]
    #: How many addresses a scan would contact.
    addresses: int
