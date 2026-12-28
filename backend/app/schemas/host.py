import uuid
from datetime import datetime
from typing import Annotated, Optional

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from app.models.host import HostRole
from app.schemas.provenance import ProvenanceRead

Hostname = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=255)]
EvidenceSource = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)
]


class HostCreate(BaseModel):
    operation_id: uuid.UUID
    hostname: Optional[Hostname] = None
    primary_role: HostRole = HostRole.UNKNOWN
    evidence_source: EvidenceSource = "manual"


class HostUpdate(BaseModel):
    """Omitted fields are left alone; only hostname may be cleared."""

    model_config = ConfigDict(extra="forbid")

    hostname: Optional[Hostname] = None
    primary_role: HostRole = Field(default=HostRole.UNKNOWN)
    evidence_source: EvidenceSource = "manual"


class HostRead(ProvenanceRead):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    operation_id: uuid.UUID
    hostname: Optional[str]
    #: What a source called it. A label only, never an identified hostname.
    observed_name: Optional[str]
    primary_role: HostRole
    created_at: datetime
    updated_at: datetime
