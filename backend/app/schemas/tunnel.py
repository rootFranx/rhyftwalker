import uuid
from datetime import datetime
from typing import Annotated, Literal, Optional

from pydantic import AfterValidator, AwareDatetime, BaseModel, ConfigDict, Field

from app.models.tunnel import TunnelState, TunnelTechnology, TunnelType
from app.routing.facts import parse_forward
from app.schemas.host import EvidenceSource
from app.schemas.provenance import ProvenanceRead


def _forward(value: Optional[str]) -> Optional[str]:
    if value is not None and parse_forward(value) is None:
        raise ValueError("Give an address and a port, such as 10.5.0.20:443")
    return value


#: Where a single forwarded port comes out, as seen from the target host.
ForwardsTo = Annotated[Optional[str], Field(max_length=255), AfterValidator(_forward)]
ListenerAddress = Annotated[Optional[str], Field(max_length=255, pattern=r"^[\w.:%\[\]-]+$")]


class TunnelCreate(BaseModel):
    operation_id: uuid.UUID
    tunnel_type: TunnelType
    technology: TunnelTechnology
    source_host_id: uuid.UUID
    target_host_id: Optional[uuid.UUID] = None
    listener_port: Optional[int] = Field(default=None, ge=1, le=65535)
    listener_protocol: Optional[str] = Field(default=None, max_length=16)
    listener_address: ListenerAddress = None
    forwards_to: ForwardsTo = None
    evidence_source: EvidenceSource = "manual"


class TunnelUpdate(BaseModel):
    """Descriptive fields only. State has its own endpoint, because state
    changes are timestamped reports rather than edits."""

    model_config = ConfigDict(extra="forbid")

    # The defaults only stand for "not sent". Neither can be cleared.
    tunnel_type: TunnelType = TunnelType.OTHER
    technology: TunnelTechnology = TunnelTechnology.MANUAL
    source_host_id: uuid.UUID = uuid.UUID(int=0)
    target_host_id: Optional[uuid.UUID] = None
    listener_port: Optional[int] = Field(default=None, ge=1, le=65535)
    listener_protocol: Optional[str] = Field(default=None, max_length=16)
    listener_address: ListenerAddress = None
    forwards_to: ForwardsTo = None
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
    listener_address: Optional[str]
    forwards_to: Optional[str]
    created_at: datetime
    updated_at: datetime


class TunnelStateReport(BaseModel):
    state: TunnelState
    # Only the backend's own adapters may report as a tool.
    source: Literal["user"] = "user"
    # Offset required: a naive time cannot be ordered against recorded ones.
    occurred_at: Optional[AwareDatetime] = None
    reporter: str = Field(default="manual", min_length=1, max_length=100)
