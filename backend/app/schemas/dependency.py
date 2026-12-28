import uuid
from datetime import datetime
from typing import Optional

from pydantic import BaseModel, ConfigDict

from app.models.dependency import DependencyType


class DependencyCreate(BaseModel):
    dependent_tunnel_id: uuid.UUID
    depends_on_tunnel_id: uuid.UUID
    dependency_type: DependencyType


class DependencyUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    dependent_tunnel_id: Optional[uuid.UUID] = None
    depends_on_tunnel_id: Optional[uuid.UUID] = None
    dependency_type: Optional[DependencyType] = None


class DependencyRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    dependent_tunnel_id: uuid.UUID
    depends_on_tunnel_id: uuid.UUID
    dependency_type: DependencyType
    created_at: datetime


class DependencyImpactResponse(BaseModel):
    tunnel_id: uuid.UUID
    impacted_tunnel_ids: list[uuid.UUID]
