import ipaddress
import uuid
from datetime import datetime
from typing import Annotated, Optional

from pydantic import AfterValidator, BaseModel, ConfigDict, Field

from app.schemas.provenance import ProvenanceRead


def _canonical_cidr(value: str) -> str:
    # strict: 10.0.0.5/24 is a host address, not a network. Saying so beats
    # silently recording a different value from the one that was entered.
    return str(ipaddress.ip_network(value.strip(), strict=True))


def _canonical_ip(value: str) -> str:
    return str(ipaddress.ip_address(value.strip()))


Cidr = Annotated[str, AfterValidator(_canonical_cidr)]
IpAddress = Annotated[str, AfterValidator(_canonical_ip)]


class NetworkCreate(BaseModel):
    operation_id: uuid.UUID
    cidr: Cidr
    label: Optional[str] = Field(default=None, max_length=255)
    is_target_scope: bool = False


class NetworkUpdate(BaseModel):
    """cidr is deliberately not editable: recorded interfaces were
    validated against it."""

    model_config = ConfigDict(extra="forbid")

    label: Optional[str] = Field(default=None, max_length=255)
    is_target_scope: bool = False


class NetworkRead(ProvenanceRead):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    operation_id: uuid.UUID
    cidr: str
    label: Optional[str]
    is_target_scope: bool
    created_at: datetime
    updated_at: datetime


class NetworkInterfaceCreate(BaseModel):
    host_id: uuid.UUID
    network_id: Optional[uuid.UUID] = None
    ip_address: IpAddress
    interface_name: Optional[str] = Field(default=None, max_length=100)


class NetworkInterfaceUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    network_id: Optional[uuid.UUID] = None
    interface_name: Optional[str] = Field(default=None, max_length=100)


class NetworkInterfaceRead(ProvenanceRead):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    host_id: uuid.UUID
    network_id: Optional[uuid.UUID]
    ip_address: str
    interface_name: Optional[str]
    mac_address: Optional[str]
    created_at: datetime
    updated_at: datetime
