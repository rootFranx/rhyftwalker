"""The source-neutral form that every collector and adapter reports in.

Keys are the source's own stable names for things. They only have to be
unique within one source, and must stay the same from one run to the next.
A value of None means the source did not say.
"""
import ipaddress
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Optional

from app.models.host import HostRole
from app.models.provenance import EntityType, SourceKind
from app.models.tunnel import TunnelState, TunnelTechnology, TunnelType


@dataclass(frozen=True)
class Source:
    kind: SourceKind
    ref: str
    name: str


@dataclass
class ObservedHost:
    key: str
    hostname: Optional[str] = None
    #: A label for display when there is no hostname. Never treated as one.
    observed_name: Optional[str] = None
    #: Only with direct evidence, such as the host relaying a tunnel.
    role: Optional[HostRole] = None
    #: Set when the operator already said which recorded host this is.
    host_id: Optional[uuid.UUID] = None
    #: False when the source is repeating something it may have learned long ago.
    #: Such a report does not make the record any fresher.
    fresh: bool = True
    details: dict[str, Any] = field(default_factory=dict)


@dataclass
class ObservedInterface:
    host_key: str
    address: str
    name: Optional[str] = None
    mac: Optional[str] = None
    #: The range the address was configured with; identifies a network on this host.
    cidr: Optional[str] = None
    #: Set when the network is already known, as it is for a scan of one scope.
    network_id: Optional[uuid.UUID] = None
    details: dict[str, Any] = field(default_factory=dict)


@dataclass
class ObservedTunnel:
    key: str
    technology: TunnelTechnology
    tunnel_type: TunnelType
    source_host_key: str
    target_host_key: Optional[str]
    state: TunnelState
    listener_port: Optional[int] = None
    listener_protocol: Optional[str] = None
    listener_address: Optional[str] = None
    forwards_to: Optional[str] = None
    details: dict[str, Any] = field(default_factory=dict)


@dataclass
class ObservedRoute:
    host_key: str
    destination: str
    gateway: Optional[str] = None
    interface_name: Optional[str] = None
    metric: Optional[int] = None
    tunnel_key: Optional[str] = None
    details: dict[str, Any] = field(default_factory=dict)


@dataclass
class Snapshot:
    """Everything one source saw in one pass."""

    source: Source
    observed_at: datetime
    hosts: list[ObservedHost] = field(default_factory=list)
    interfaces: list[ObservedInterface] = field(default_factory=list)
    tunnels: list[ObservedTunnel] = field(default_factory=list)
    routes: list[ObservedRoute] = field(default_factory=list)
    #: Whether this pass would have seen (type, key) had it been there. Only
    #: then does its absence mean anything.
    covers: Callable[[EntityType, str], bool] = lambda _type, _key: True
    warnings: list[str] = field(default_factory=list)


def interface_details(value: str) -> tuple[str, Optional[str]] | None:
    """Split "10.0.0.5/24" into its address and network.

    Returns None for addresses that say nothing about reach: loopback,
    link-local and multicast. A single-address prefix has no network.
    """
    parsed = ipaddress.ip_interface(value)
    address = parsed.ip
    if address.is_loopback or address.is_link_local or address.is_multicast or address.is_unspecified:
        return None
    single = parsed.network.prefixlen == parsed.network.max_prefixlen
    return str(address), None if single else str(parsed.network)


def route_destination(value: str) -> str | None:
    """Canonical destination, or None for ranges that say nothing about reach."""
    if value == "default":
        return "0.0.0.0/0"
    network = ipaddress.ip_network(value, strict=False)
    if network.is_loopback or network.is_link_local or network.is_multicast:
        return None
    if str(network) == "255.255.255.255/32":
        return None
    return str(network)
