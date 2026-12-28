import uuid
from datetime import datetime
from typing import Optional

from pydantic import BaseModel, ConfigDict

from app.models.event import EventSource
from app.models.tunnel import TunnelState, TunnelTechnology, TunnelType


class TunnelCreate(BaseModel):
    operation_id: uuid.UUID
    tunnel_type: TunnelType
    technology: TunnelTechnology
    source_host_id: uuid.UUID
    target_host_id: Optional[uuid.UUID] = None
    listener_port: Optional[int] = None
    listener_protocol: Optional[str] = None
    evidence_source: str = "manual"


class TunnelRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    operation_id: uuid.UUID
    tunnel_type: TunnelType
    technology: TunnelTechnology
    source_host_id: uuid.UUID
    target_host_id: Optional[uuid.UUID]
    state: TunnelState
    listener_port: Optional[int]
    listener_protocol: Optional[str]
    evidence_source: str
    created_at: datetime


class TunnelStateReport(BaseModel):
    state: TunnelState
    source: EventSource = EventSource.USER
    occurred_at: Optional[datetime] = None
    reporter: str = "manual"
