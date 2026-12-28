import uuid
from datetime import datetime
from typing import Optional

from pydantic import BaseModel, ConfigDict

from app.models.host import HostRole


class HostCreate(BaseModel):
    operation_id: uuid.UUID
    hostname: Optional[str] = None
    primary_role: HostRole = HostRole.UNKNOWN
    evidence_source: str = "manual"


class HostRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    operation_id: uuid.UUID
    hostname: Optional[str]
    primary_role: HostRole
    evidence_source: str
    created_at: datetime
