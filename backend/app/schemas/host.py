import uuid
from datetime import datetime
from typing import Annotated, Optional

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from app.models.host import HostRole
from app.schemas.network import IpAddress
from app.schemas.provenance import ProvenanceRead

Hostname = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=255)]
EvidenceSource = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)
]


class HostCreate(BaseModel):
    operation_id: uuid.UUID
    hostname: Optional[Hostname] = None
    primary_role: HostRole = HostRole.UNKNOWN
    is_important: bool = False
    evidence_source: EvidenceSource = "manual"
    #: Its first interface, recorded with it: a host is of little use without one.
    ip_address: Optional[IpAddress] = None
    network_id: Optional[uuid.UUID] = None
    interface_name: Optional[str] = Field(default=None, max_length=100)

    @model_validator(mode="after")
    def _interface_needs_an_address(self) -> "HostCreate":
        if self.ip_address is None and (self.network_id or self.interface_name):
            raise ValueError("Enter the address it has there")
        return self


class HostUpdate(BaseModel):
    """Omitted fields are left alone; only hostname may be cleared."""

    model_config = ConfigDict(extra="forbid")

    hostname: Optional[Hostname] = None
    primary_role: HostRole = Field(default=HostRole.UNKNOWN)
    is_important: bool = False
    evidence_source: EvidenceSource = "manual"


class HostRead(ProvenanceRead):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    operation_id: uuid.UUID
    hostname: Optional[str]
    #: What a source called it. A label only, never an identified hostname.
    observed_name: Optional[str]
    primary_role: HostRole
    #: The operator is alerted when no route leads to it any more.
    is_important: bool
    created_at: datetime
    updated_at: datetime
