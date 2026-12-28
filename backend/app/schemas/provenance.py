import uuid
from datetime import datetime
from typing import Any, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field

from app.models.provenance import EntityType, ReviewStatus, SourceKind


class ProvenanceRead(BaseModel):
    """How far a record can be trusted. Part of every record a source can report."""

    evidence_source: str
    review_status: ReviewStatus
    confirmed_fields: list[str]
    last_observed_at: Optional[datetime]
    is_stale: bool


class ObservationRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    entity_type: EntityType
    entity_id: uuid.UUID
    source_kind: SourceKind
    source_ref: str
    source_name: str
    data: dict[str, Any]
    conflicts: dict[str, Any]
    first_observed_at: datetime
    last_observed_at: datetime
    missing_since: Optional[datetime]


class RoutingEntryRead(ProvenanceRead):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    host_id: uuid.UUID
    destination: str
    gateway: Optional[str]
    interface_name: Optional[str]
    metric: Optional[int]
    network_id: Optional[uuid.UUID]
    tunnel_id: Optional[uuid.UUID]
    created_at: datetime
    updated_at: datetime


class ReviewItem(BaseModel):
    type: EntityType
    id: uuid.UUID


class ReviewRequest(BaseModel):
    operation_id: uuid.UUID
    action: Literal["accept", "reject"]
    items: list[ReviewItem] = Field(min_length=1, max_length=1000)


class SettleRequest(BaseModel):
    field: str = Field(max_length=100)
    use: Literal["reported", "recorded"]


class MergeRequest(BaseModel):
    duplicate_id: uuid.UUID
