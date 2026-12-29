import ipaddress
import uuid
from datetime import datetime
from typing import Annotated, Literal, Optional

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, StringConstraints

from app.ingest.records import route_destination
from app.schemas.host import EvidenceSource
from app.schemas.network import IpAddress
from app.schemas.provenance import ProvenanceRead


def _destination(value: str) -> str:
    value = value.strip()
    if value.lower() != "default":
        # strict: 10.0.0.5/24 is a host address, not a range.
        ipaddress.ip_network(value, strict=True)
    destination = route_destination(value.lower())
    if destination is None:
        raise ValueError("A loopback, link-local or multicast range says nothing about reach")
    return destination


def _gateway(value: str) -> str:
    address = ipaddress.ip_address(value)
    if address.is_unspecified or address.is_loopback or address.is_multicast:
        raise ValueError(f"{value} cannot be a gateway")
    return value


#: A range, a single address, or "default".
Destination = Annotated[str, Field(max_length=64), AfterValidator(_destination)]
Gateway = Annotated[Optional[Annotated[IpAddress, AfterValidator(_gateway)]], Field(default=None)]
InterfaceName = Annotated[
    Optional[Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]],
    Field(default=None),
]
#: The largest metric a system allows.
Metric = Annotated[Optional[int], Field(default=None, ge=0, le=4_294_967_295)]
Protocol = Optional[Literal["tcp", "udp"]]


class RoutingEntryCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    host_id: uuid.UUID
    destination: Destination
    gateway: Gateway
    interface_name: InterfaceName
    metric: Metric
    #: The recorded network this leads to, when that is known.
    network_id: Optional[uuid.UUID] = None
    #: The tunnel it goes into. It has to start at this host.
    tunnel_id: Optional[uuid.UUID] = None
    #: Set when nothing else gets through this way.
    protocol: Protocol = None
    evidence_source: EvidenceSource = "manual"


class RoutingEntryUpdate(BaseModel):
    """Only what is sent is changed. The host is fixed: the same line in another
    table is another entry."""

    model_config = ConfigDict(extra="forbid")

    destination: Destination = ""
    gateway: Gateway
    interface_name: InterfaceName
    metric: Metric
    network_id: Optional[uuid.UUID] = None
    tunnel_id: Optional[uuid.UUID] = None
    protocol: Protocol = None
    evidence_source: EvidenceSource = "manual"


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
    protocol: Optional[str]
    created_at: datetime
    updated_at: datetime
