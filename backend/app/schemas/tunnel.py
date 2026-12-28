import uuid
from datetime import datetime
from typing import Literal, Optional

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

from app.models.tunnel import TunnelState, TunnelTechnology, TunnelType
from app.schemas.host import EvidenceSource
from app.schemas.provenance import ProvenanceRead


class TunnelCreate(BaseModel):
    operation_id: uuid.UUID
    tunnel_type: TunnelType
    technology: TunnelTechnology
    source_host_id: uuid.UUID
    target_host_id: Optional[uuid.UUID] = None
    listener_port: Optional[int] = Field(default=None, ge=1, le=65535)
    listener_protocol: Optional[str] = Field(default=None, max_length=16)
    evidence_source: EvidenceSource = "manual"


class TunnelUpdate(BaseModel):
    """Descriptive fields only. State has its own endpoint, because state
    changes are timestamped reports rather than edits."""

    model_config = ConfigDict(extra="forbid")

    target_host_id: Optional[uuid.UUID] = None
    listener_port: Optional[int] = Field(default=None, ge=1, le=65535)
    listener_protocol: Optional[str] = Field(default=None, max_length=16)
    evidence_source: EvidenceSource = "manual"


class TunnelRead(ProvenanceRead):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    operation_id: uuid.UUID
    tunnel_type: TunnelType
    technology: TunnelTechnology
    source_host_id: uuid.UUID
    target_host_id: Optional[uuid.UUID]
    state: TunnelState
    state_updated_at: Optional[datetime]
    last_verified_at: Optional[datetime]
    listener_port: Optional[int]
    listener_protocol: Optional[str]
    created_at: datetime
    updated_at: datetime


class TunnelStateReport(BaseModel):
    state: TunnelState
    # Only the backend's own adapters may report as a tool.
    source: Literal["user"] = "user"
    # Offset required: a naive time cannot be ordered against recorded ones.
    occurred_at: Optional[AwareDatetime] = None
    reporter: str = Field(default="manual", min_length=1, max_length=100)
