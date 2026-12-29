"""Everything recorded about an operation, read once.

The JSON, the tables and the report are all made from this, so they cannot
disagree about what exists or what it is called.
"""
import uuid
from collections import defaultdict
from dataclasses import dataclass
from typing import Any, Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.alert import Alert, AlertStatus
from app.models.dependency import Dependency
from app.models.discovery import DiscoveryJob, DiscoveryScope
from app.models.event import Event
from app.models.host import Host, NetworkInterface
from app.models.integration import Integration
from app.models.network import Network
from app.models.note import Note
from app.models.operation import Operation
from app.models.provenance import EntityType, Observation, ReviewStatus
from app.models.routing import RoutingEntry
from app.models.tunnel import Tunnel


@dataclass
class Records:
    operation: Operation
    #: The log had this event last when the reading began.
    latest_event: Optional[int]
    networks: dict[uuid.UUID, Network]
    hosts: dict[uuid.UUID, Host]
    interfaces: dict[uuid.UUID, NetworkInterface]
    tunnels: dict[uuid.UUID, Tunnel]
    routes: dict[uuid.UUID, RoutingEntry]
    dependencies: list[Dependency]
    observations: list[Observation]
    notes: list[Note]
    alerts: list[Alert]
    scan_ranges: list[DiscoveryScope]
    scans: list[DiscoveryJob]
    tools: list[Integration]
    #: Records an operator dismissed. They are counted and not listed.
    rejected: int

    # -- names, as the interface has them -----------------------------------

    def host_name(self, id_: Optional[uuid.UUID]) -> str:
        host = self.hosts.get(id_) if id_ else None
        if host is None:
            return "unknown host"
        return host.hostname or host.observed_name or f"unnamed {str(host.id)[:8]}"

    def network_name(self, id_: Optional[uuid.UUID]) -> str:
        network = self.networks.get(id_) if id_ else None
        if network is None:
            return ""
        return f"{network.label} ({network.cidr})" if network.label else network.cidr

    def tunnel_name(self, id_: Optional[uuid.UUID]) -> str:
        tunnel = self.tunnels.get(id_) if id_ else None
        if tunnel is None:
            return "a tunnel that is no longer recorded"
        source = self.host_name(tunnel.source_host_id)
        return f"{source} → {self.host_name(tunnel.target_host_id)}" if tunnel.target_host_id else f"{source} listener"

    def name_of(self, type_: str, id_: uuid.UUID) -> str:
        if type_ == EntityType.HOST.value:
            return self.host_name(id_)
        if type_ == EntityType.NETWORK.value:
            return self.network_name(id_)
        if type_ == EntityType.TUNNEL.value:
            return self.tunnel_name(id_)
        if type_ == EntityType.INTERFACE.value:
            item = self.interfaces[id_]
            return f"{item.ip_address} on {self.host_name(item.host_id)}"
        route = self.routes[id_]
        return f"route to {route.destination} on {self.host_name(route.host_id)}"

    def interfaces_of(self) -> dict[uuid.UUID, list[NetworkInterface]]:
        found: dict[uuid.UUID, list[NetworkInterface]] = defaultdict(list)
        for item in self.interfaces.values():
            found[item.host_id].append(item)
        return found


def tunnel_kind(tunnel: Tunnel) -> str:
    kind = f"{tunnel.technology.value} {tunnel.tunnel_type.value.replace('_', ' ')}"
    if tunnel.listener_port:
        kind += f" :{tunnel.listener_port}" + (f"/{tunnel.listener_protocol}" if tunnel.listener_protocol else "")
    return kind


def read(session: Session, operation: Operation) -> Records:
    """Rejected records are left behind, and with them whatever refers to one."""
    op, rejected = operation.id, 0
    # First, so everything the log says up to here is in what follows.
    latest = session.scalar(select(func.max(Event.id)).where(Event.operation_id == op))

    def listed(model: Any, stmt: Any = None) -> dict[uuid.UUID, Any]:
        nonlocal rejected
        stmt = select(model).where(model.operation_id == op) if stmt is None else stmt
        rows = session.scalars(stmt.order_by(model.created_at, model.id)).all()
        rejected += sum(1 for row in rows if row.review_status is ReviewStatus.REJECTED)
        return {row.id: row for row in rows if row.review_status is not ReviewStatus.REJECTED}

    def of_host(model: Any) -> Any:
        return select(model).join(Host, model.host_id == Host.id).where(Host.operation_id == op)

    def every(model: Any) -> list[Any]:
        return list(session.scalars(select(model).where(model.operation_id == op).order_by(model.created_at, model.id)))

    networks, hosts = listed(Network), listed(Host)
    interfaces = {k: v for k, v in listed(NetworkInterface, of_host(NetworkInterface)).items() if v.host_id in hosts}
    tunnels = {
        k: v for k, v in listed(Tunnel).items()
        if v.source_host_id in hosts and (v.target_host_id is None or v.target_host_id in hosts)
    }  # fmt: skip
    routes = {k: v for k, v in listed(RoutingEntry, of_host(RoutingEntry)).items() if v.host_id in hosts}
    dependencies = session.scalars(
        select(Dependency).join(Tunnel, Dependency.dependent_tunnel_id == Tunnel.id).where(Tunnel.operation_id == op)
        .order_by(Dependency.created_at, Dependency.id)
    )  # fmt: skip
    known: dict[str, Any] = {"host": hosts, "network": networks, "interface": interfaces, "tunnel": tunnels, "route": routes}
    return Records(
        operation=operation, latest_event=latest, networks=networks, hosts=hosts, interfaces=interfaces,
        tunnels=tunnels, routes=routes,
        dependencies=[d for d in dependencies if d.dependent_tunnel_id in tunnels and d.depends_on_tunnel_id in tunnels],
        observations=[o for o in every(Observation) if o.entity_id in known[o.entity_type.value]],
        notes=[n for n in every(Note) if n.entity_id in known[n.entity_type]],
        alerts=[a for a in every(Alert) if a.status != AlertStatus.WATCHING.value],
        scan_ranges=every(DiscoveryScope), scans=every(DiscoveryJob), tools=every(Integration), rejected=rejected,
    )  # fmt: skip


@dataclass
class Ports:
    """What one scan last found on one host. Two scans can disagree, so they stay apart."""

    host_id: uuid.UUID
    observation: Observation
    open: list[int]
    refused: list[int]


def ports(records: Records) -> list[Ports]:
    found = []
    for item in records.observations:
        details = item.data.get("details") or {}
        if item.entity_type is EntityType.HOST and isinstance(details.get("open_ports"), list):
            found.append(Ports(item.entity_id, item, details["open_ports"], details.get("refused_ports") or []))
    return found
