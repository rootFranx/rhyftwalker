"""Matches what a source saw against what is recorded.

The rules, in order:

1. A thing this source reported before is the same record, by its key.
2. Otherwise it may match a record someone else made, on strong evidence only.
   Anything weaker stays a separate record that an operator can merge, because
   the same address range routinely exists behind different pivots.
3. Otherwise it is a new record, marked discovered.

A reported value never replaces one an operator set, nor one another live
source still reports. It is kept beside it as a conflict instead.
"""
import enum
import ipaddress
import uuid
from collections import defaultdict
from collections.abc import Callable
from datetime import date, datetime
from typing import Any, Optional

from sqlalchemy import func, select, text, update
from sqlalchemy.orm import Session

from app.events.bus import record_event
from app.ingest.records import (
    ObservedHost,
    ObservedInterface,
    ObservedRoute,
    ObservedTunnel,
    Snapshot,
    Source,
)
from app.models.base import Base
from app.models.dependency import Dependency
from app.models.event import EventSource
from app.models.host import Host, HostRole, NetworkInterface
from app.models.network import Network
from app.models.provenance import EntityType, Observation, ReviewStatus
from app.models.routing import RoutingEntry
from app.models.tunnel import Tunnel, TunnelState, TunnelTechnology, TunnelType
from app.services.tunnel_state_service import apply_tunnel_state_report

MODELS: dict[EntityType, type[Any]] = {
    EntityType.HOST: Host,
    EntityType.NETWORK: Network,
    EntityType.INTERFACE: NetworkInterface,
    EntityType.TUNNEL: Tunnel,
    EntityType.ROUTE: RoutingEntry,
}
_GENERIC_HOSTNAMES = {"localhost", "localhost.localdomain", "raspberrypi", "kali", "ubuntu", "debian"}


def lock_operation(session: Session, operation_id: uuid.UUID) -> None:
    """One reconciliation at a time per operation, so two sources reporting the
    same thing at once cannot both create it. Released with the transaction."""
    session.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:id, 0))"), {"id": str(operation_id)}
    )


def jsonable(value: Any) -> Any:
    if isinstance(value, enum.Enum):
        return value.value
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    return str(value) if isinstance(value, uuid.UUID) else value


def snapshot_of(entity: Any) -> dict[str, Any]:
    """Every recorded value, so the log can still say what a removed record held."""
    return {
        column.key: jsonable(getattr(entity, column.key)) for column in entity.__mapper__.column_attrs
    }


def is_blank(value: Any) -> bool:
    return value is None or value is HostRole.UNKNOWN


def entity_name(session: Session, entity: Base) -> str:
    """Kept in event payloads, so the log still reads well after a merge."""
    if isinstance(entity, Host):
        return entity.hostname or entity.observed_name or "unidentified host"
    if isinstance(entity, Network):
        return f"{entity.label} ({entity.cidr})" if entity.label else entity.cidr
    if isinstance(entity, NetworkInterface):
        return entity.ip_address
    if isinstance(entity, RoutingEntry):
        return entity.destination
    if isinstance(entity, Dependency):
        ends = [session.get(Tunnel, id_) for id_ in (entity.dependent_tunnel_id, entity.depends_on_tunnel_id)]
        return " depends on ".join(entity_name(session, end) for end in ends if end)
    assert isinstance(entity, Tunnel)
    hosts = [session.get(Host, id_) for id_ in (entity.source_host_id, entity.target_host_id) if id_]
    return " → ".join(entity_name(session, host) for host in hosts if host)


def record_entity_event(
    session: Session,
    operation_id: uuid.UUID,
    event_type: str,
    entity_type: EntityType,
    entity: Any,
    source: EventSource,
    **payload: Any,
) -> None:
    record_event(
        session,
        operation_id=operation_id,
        event_type=event_type,
        source=source,
        about=entity,
        payload={
            "entity_type": entity_type.value,
            "entity_id": str(entity.id),
            "name": entity_name(session, entity),
            **payload,
        },
    )


def _globally_unique_mac(mac: Optional[str]) -> bool:
    """Virtual interfaces invent their own MAC and mark it locally administered.
    Those repeat between machines, so they identify nothing."""
    return mac is not None and not int(mac[:2], 16) & 0b10


class _Reconciler:
    def __init__(self, session: Session, operation_id: uuid.UUID, snapshot: Snapshot) -> None:
        self.session = session
        self.operation_id = operation_id
        self.snapshot = snapshot
        self.source = snapshot.source
        self.now = snapshot.observed_at
        self.counts = {"created": 0, "updated": 0, "unchanged": 0, "missing": 0, "conflicts": 0}
        self.seen: set[tuple[EntityType, str]] = set()
        self.touched: dict[EntityType, set[uuid.UUID]] = defaultdict(set)
        self.hosts: dict[str, Host] = {}
        self.fresh_hosts = {item.key for item in snapshot.hosts if item.fresh}
        self.tunnels: dict[str, Tunnel] = {}
        self.interfaces_by_host: dict[str, list[ObservedInterface]] = defaultdict(list)
        for item in snapshot.interfaces:
            self.interfaces_by_host[item.host_key].append(item)
        self.known = {
            (o.entity_type, o.external_key): o
            for o in session.scalars(
                select(Observation).where(
                    Observation.operation_id == operation_id,
                    Observation.source_kind == self.source.kind,
                    Observation.source_ref == self.source.ref,
                )
            )
        }

    def run(self) -> dict[str, int]:
        for host in self.snapshot.hosts:
            self._host(host)
        for interface in self.snapshot.interfaces:
            self._interface(interface)
        for tunnel in self.snapshot.tunnels:
            self._tunnel(tunnel)
        for route in self.snapshot.routes:
            self._route(route)
        self._missing()
        self._touch()
        self.session.flush()
        return self.counts

    # -- shared by every record type ------------------------------------

    def _observe(
        self,
        type_: EntityType,
        key: str,
        *,
        fixed: dict[str, Any],
        fields: dict[str, Any],
        details: dict[str, Any],
        find: Callable[[], Any],
        fresh: bool = True,
    ) -> Any:
        """Create or update one record. `fixed` is only used on creation."""
        self.seen.add((type_, key))
        observation = self.known.get((type_, key))
        entity = self.session.get(MODELS[type_], observation.entity_id) if observation else None
        if entity is None:
            entity = find()
        created = entity is None
        if created:
            present = {name: value for name, value in fields.items() if value is not None}
            entity = MODELS[type_](
                **fixed,
                **present,
                review_status=ReviewStatus.DISCOVERED,
                evidence_source=self.source.name[:100],
            )
            self.session.add(entity)
            self.session.flush()
        if observation is None:
            observation = Observation(
                operation_id=self.operation_id,
                entity_type=type_,
                source_kind=self.source.kind,
                source_ref=self.source.ref,
                external_key=key,
                first_observed_at=self.now,
                conflicts={},
            )
            self.session.add(observation)
            self.known[(type_, key)] = observation
        observation.entity_id = entity.id
        observation.source_name = self.source.name
        if fresh or observation.last_observed_at is None:
            observation.last_observed_at = self.now
        observation.missing_since = None
        observation.data = {
            "fields": {name: jsonable(value) for name, value in fields.items() if value is not None},
            "details": details,
        }
        self.session.flush()

        if entity.review_status is ReviewStatus.REJECTED:
            return entity
        if fresh or entity.last_observed_at is None:
            self.touched[type_].add(entity.id)
        if created:
            self.counts["created"] += 1
            self._event("record_discovered", type_, entity, record=snapshot_of(entity))
            return entity
        returned = entity.stale_since is not None
        if returned:
            entity.stale_since = None
            self._event("record_seen_again", type_, entity)
        changes = self._apply(type_, entity, observation, fields)
        self.counts["updated" if changes or returned else "unchanged"] += 1
        return entity

    def _repoint(self, type_: EntityType, key: str, entity_id: uuid.UUID) -> None:
        """An operator's statement of which record this is outranks the key."""
        observation = self.known.get((type_, key))
        if observation is None or observation.entity_id == entity_id:
            return
        previous = self.session.get(MODELS[type_], observation.entity_id)
        observation.entity_id = entity_id
        observation.conflicts = {}
        self.session.flush()
        if previous is not None and not self._seen_by_anyone(type_, previous.id):
            previous.stale_since = self.now

    def _apply(
        self, type_: EntityType, entity: Any, observation: Observation, fields: dict[str, Any]
    ) -> dict[str, Any]:
        changes: dict[str, Any] = {}
        conflicts: dict[str, Any] = {}
        for name, value in fields.items():
            current = getattr(entity, name)
            if value is None or current == value:
                continue
            held = name in entity.confirmed_fields or (
                not is_blank(current) and self._backed_elsewhere(observation, name, current)
            )
            if not held:
                changes[name] = {"from": jsonable(current), "to": jsonable(value)}
                setattr(entity, name, value)
                continue
            before = observation.conflicts.get(name)
            if before is not None and before["reported"] != jsonable(value):
                before = None
            conflicts[name] = {
                "recorded": jsonable(current),
                "reported": jsonable(value),
                "dismissed": before is not None and before["dismissed"],
            }
            if before is None:
                self.counts["conflicts"] += 1
                self._event("observation_conflict", type_, entity, field=name, **conflicts[name])
        if observation.conflicts != conflicts:
            observation.conflicts = conflicts
        if changes:
            self._event("record_changed", type_, entity, changes=changes)
        return changes

    def _backed_elsewhere(self, own: Observation, name: str, current: Any) -> bool:
        others = self.session.scalars(
            select(Observation).where(
                Observation.entity_type == own.entity_type,
                Observation.entity_id == own.entity_id,
                Observation.id != own.id,
                Observation.missing_since.is_(None),
            )
        )
        return any(o.data.get("fields", {}).get(name) == jsonable(current) for o in others)

    def _event(self, event_type: str, type_: EntityType, entity: Any, **payload: Any) -> None:
        record_entity_event(
            self.session,
            self.operation_id,
            event_type,
            type_,
            entity,
            EventSource.ADAPTER,
            source_name=self.source.name,
            **payload,
        )

    # -- hosts ----------------------------------------------------------

    def _host(self, item: ObservedHost) -> None:
        if item.host_id is not None:
            self._repoint(EntityType.HOST, item.key, item.host_id)
        self.hosts[item.key] = self._observe(
            EntityType.HOST,
            item.key,
            fixed={"operation_id": self.operation_id},
            fields={
                "hostname": item.hostname,
                "observed_name": item.observed_name,
                "primary_role": item.role,
            },
            details=item.details,
            find=lambda: self._find_host(item),
            fresh=item.fresh,
        )

    def _find_host(self, item: ObservedHost) -> Optional[Host]:
        if item.host_id is not None:
            return self.session.get(Host, item.host_id)
        in_operation = (
            select(NetworkInterface, Host)
            .join(Host, NetworkInterface.host_id == Host.id)
            .where(Host.operation_id == self.operation_id)
        )
        matches: dict[uuid.UUID, Host] = {}
        for interface in self.interfaces_by_host[item.key]:
            if interface.network_id is not None:
                rows = self.session.execute(
                    in_operation.where(
                        NetworkInterface.network_id == interface.network_id,
                        NetworkInterface.ip_address == interface.address,
                    )
                )
                matches.update({host.id: host for _, host in rows})
                continue
            if _globally_unique_mac(interface.mac):
                rows = self.session.execute(
                    in_operation.where(NetworkInterface.mac_address == interface.mac)
                )
                matches.update({host.id: host for _, host in rows})
            if item.hostname and item.hostname.lower() not in _GENERIC_HOSTNAMES:
                rows = self.session.execute(
                    in_operation.where(
                        func.lower(Host.hostname) == item.hostname.lower(),
                        NetworkInterface.ip_address == interface.address,
                    )
                )
                for recorded, host in rows:
                    if not (recorded.mac_address and interface.mac and recorded.mac_address != interface.mac):
                        matches[host.id] = host
        # Two candidates means the evidence does not single one out.
        return next(iter(matches.values())) if len(matches) == 1 else None

    # -- networks and interfaces ----------------------------------------

    def _network(self, host: Host, host_key: str, cidr: str, evidence: str) -> Optional[Network]:
        """The network with this range as seen from this host, and no other."""

        def find() -> Optional[Network]:
            on_host = self.session.scalars(
                select(Network)
                .join(NetworkInterface, NetworkInterface.network_id == Network.id)
                .where(NetworkInterface.host_id == host.id, Network.cidr == cidr)
            ).first()
            if on_host is not None:
                return on_host
            return self.session.scalars(
                select(Network)
                .join(RoutingEntry, RoutingEntry.network_id == Network.id)
                .where(RoutingEntry.host_id == host.id, Network.cidr == cidr)
            ).first()

        network = self._observe(
            EntityType.NETWORK,
            f"{host_key}/{cidr}",
            fixed={"operation_id": self.operation_id, "cidr": cidr},
            fields={},
            details={"evidence": evidence},
            find=find,
            fresh=host_key in self.fresh_hosts,
        )
        return None if network.review_status is ReviewStatus.REJECTED else network

    def _interface(self, item: ObservedInterface) -> None:
        host = self.hosts[item.host_key]
        if host.review_status is ReviewStatus.REJECTED:
            return
        key = f"{item.host_key}/{item.name or ''}/{item.address}"
        existing = self.session.scalars(
            select(NetworkInterface).where(
                NetworkInterface.host_id == host.id, NetworkInterface.ip_address == item.address
            )
        ).first()
        network_id = item.network_id
        if network_id is None and item.cidr is not None:
            placed = existing.network if existing is not None else None
            if placed is None:
                network = self._network(host, item.host_key, item.cidr, f"address {item.address}")
                network_id = network.id if network else None
            elif placed.cidr == item.cidr:
                # Already placed on a network with this range: that is the one,
                # including when an operator has moved it there since.
                network_key = f"{item.host_key}/{item.cidr}"
                self._repoint(EntityType.NETWORK, network_key, placed.id)
                network = self._observe(
                    EntityType.NETWORK,
                    network_key,
                    fixed={},
                    fields={},
                    details={"evidence": f"address {item.address}"},
                    find=lambda: placed,
                    fresh=item.host_key in self.fresh_hosts,
                )
                network_id = network.id
        self._observe(
            EntityType.INTERFACE,
            key,
            fixed={"host_id": host.id, "ip_address": item.address},
            fields={"interface_name": item.name, "mac_address": item.mac, "network_id": network_id},
            details={**item.details, **({"cidr": item.cidr} if item.cidr else {})},
            find=lambda: existing,
            fresh=item.host_key in self.fresh_hosts,
        )

    # -- tunnels --------------------------------------------------------

    def _tunnel(self, item: ObservedTunnel) -> None:
        source = self.hosts[item.source_host_key]
        target = self.hosts[item.target_host_key] if item.target_host_key else None
        if ReviewStatus.REJECTED in (source.review_status, target and target.review_status):
            return
        if target is source:
            target = None
        tunnel: Tunnel = self._observe(
            EntityType.TUNNEL,
            item.key,
            fixed={"operation_id": self.operation_id, "technology": item.technology},
            fields={
                "source_host_id": source.id,
                "target_host_id": target.id if target else None,
                "tunnel_type": item.tunnel_type,
                "listener_port": item.listener_port,
                "listener_protocol": item.listener_protocol,
                "listener_address": item.listener_address,
                "forwards_to": item.forwards_to,
            },
            details={**item.details, "reported_state": item.state.value},
            find=lambda: self._find_declared_tunnel(item, source, target),
        )
        self.tunnels[item.key] = tunnel
        if tunnel.review_status is ReviewStatus.REJECTED:
            return
        self._report_state(tunnel, item.state)
        if item.state is not TunnelState.UNKNOWN:
            self._quietly_set(EntityType.TUNNEL, {tunnel.id}, last_verified_at=self.now)

    def _find_declared_tunnel(
        self, item: ObservedTunnel, source: Host, target: Optional[Host]
    ) -> Optional[Tunnel]:
        """One the operator declared by hand, if exactly one fits."""
        reported = select(Observation.entity_id).where(Observation.entity_type == EntityType.TUNNEL)
        candidates = self.session.scalars(
            select(Tunnel).where(
                Tunnel.operation_id == self.operation_id,
                Tunnel.technology == item.technology,
                Tunnel.source_host_id == source.id,
                Tunnel.target_host_id == (target.id if target else None),
                Tunnel.id.not_in(reported),
            )
        ).all()
        # Ligolo has one main tunnel per agent, whatever type it was declared as.
        any_type = (
            item.technology is TunnelTechnology.LIGOLO and item.tunnel_type is TunnelType.OTHER
        )
        fitting = [
            t
            for t in candidates
            if (any_type or t.tunnel_type is item.tunnel_type)
            and (None in (t.listener_port, item.listener_port) or t.listener_port == item.listener_port)
        ]
        return fitting[0] if len(fitting) == 1 else None

    def _report_state(self, tunnel: Tunnel, state: TunnelState) -> None:
        report_state_change(self.session, tunnel, state, self.source, self.now)

    # -- routes ---------------------------------------------------------

    def _route(self, item: ObservedRoute) -> None:
        host = self.hosts[item.host_key]
        if host.review_status is ReviewStatus.REJECTED:
            return
        tunnel = self.tunnels.get(item.tunnel_key) if item.tunnel_key else None
        network = self._route_network(host, item, tunnel)
        self._observe(
            EntityType.ROUTE,
            "/".join(
                (item.host_key, item.destination, item.gateway or "", item.interface_name or "")
            ),
            fixed={"host_id": host.id, "destination": item.destination},
            fields={
                "gateway": item.gateway,
                "interface_name": item.interface_name,
                "metric": item.metric,
                "network_id": network.id if network else None,
                "tunnel_id": tunnel.id if tunnel else None,
            },
            details=item.details,
            find=lambda: self._find_declared_route(item, host, tunnel),
        )

    def _find_declared_route(
        self, item: ObservedRoute, host: Host, tunnel: Optional[Tunnel]
    ) -> Optional[RoutingEntry]:
        """The same line recorded already. By hand it may say less, but not anything else."""
        candidates = self.session.scalars(
            select(RoutingEntry)
            .where(RoutingEntry.host_id == host.id, RoutingEntry.destination == item.destination)
            .order_by(RoutingEntry.created_at, RoutingEntry.id)
        ).all()
        reported: dict[str, Any] = {"gateway": item.gateway, "interface_name": item.interface_name}
        for entry in candidates:
            if all(getattr(entry, name) == value for name, value in reported.items()):
                return entry
        observed = set(
            self.session.scalars(
                select(Observation.entity_id).where(Observation.entity_id.in_([entry.id for entry in candidates]))
            )
        )
        reported["tunnel_id"] = tunnel.id if tunnel else None
        fitting = [
            entry
            for entry in candidates
            if entry.id not in observed
            and all(getattr(entry, name) in (None, value) for name, value in reported.items())
        ]
        return fitting[0] if len(fitting) == 1 else None

    def _route_network(
        self, host: Host, item: ObservedRoute, tunnel: Optional[Tunnel]
    ) -> Optional[Network]:
        destination = ipaddress.ip_network(item.destination)
        if destination.prefixlen in (0, destination.max_prefixlen):
            return None
        if tunnel is not None and tunnel.target_host_id is not None:
            # A range routed into a tunnel is the one the far end is attached to.
            behind = self.session.scalars(
                select(Network)
                .join(NetworkInterface, NetworkInterface.network_id == Network.id)
                .where(
                    NetworkInterface.host_id == tunnel.target_host_id,
                    Network.cidr == item.destination,
                )
            ).first()
            if behind is not None:
                return behind
        return self._network(host, item.host_key, item.destination, "routing table")

    # -- absence and freshness ------------------------------------------

    def _missing(self) -> None:
        for (type_, key), observation in self.known.items():
            if (type_, key) in self.seen or observation.missing_since is not None:
                continue
            if not self.snapshot.covers(type_, key):
                continue
            observation.missing_since = self.now
            self.session.flush()
            entity = self.session.get(MODELS[type_], observation.entity_id)
            if entity is None or entity.review_status is ReviewStatus.REJECTED:
                continue
            self.counts["missing"] += 1
            if isinstance(entity, Tunnel):
                self._report_state(entity, TunnelState.DISCONNECTED)
            if not self._seen_by_anyone(type_, observation.entity_id):
                entity.stale_since = self.now
                self._event("record_missing", type_, entity)

    def _seen_by_anyone(self, type_: EntityType, entity_id: uuid.UUID) -> bool:
        return (
            self.session.scalars(
                select(Observation.id).where(
                    Observation.entity_type == type_,
                    Observation.entity_id == entity_id,
                    Observation.missing_since.is_(None),
                )
            ).first()
            is not None
        )

    def _touch(self) -> None:
        for type_, ids in self.touched.items():
            self._quietly_set(type_, ids, last_observed_at=self.now)

    def _quietly_set(self, type_: EntityType, ids: set[uuid.UUID], **values: Any) -> None:
        """Being seen again is not an edit, so updated_at stays as it was."""
        self.session.flush()
        model: Any = MODELS[type_]
        self.session.execute(
            update(model).where(model.id.in_(ids)).values(updated_at=model.updated_at, **values)
        )


def report_state_change(
    session: Session, tunnel: Tunnel, state: TunnelState, source: Source, at: datetime
) -> None:
    """Log a state report only when it says something new."""
    if tunnel.state is state and tunnel.state_updated_at is not None:
        return
    apply_tunnel_state_report(
        session,
        tunnel_id=tunnel.id,
        reported_state=state,
        source=EventSource.ADAPTER,
        occurred_at=at,
        reporter=source.name,
    )


def reconcile(session: Session, operation_id: uuid.UUID, snapshot: Snapshot) -> dict[str, int]:
    """Record a snapshot. Does not commit; the caller owns the transaction."""
    lock_operation(session, operation_id)
    return _Reconciler(session, operation_id, snapshot).run()


def source_lost(session: Session, operation_id: uuid.UUID, source: Source, at: datetime) -> int:
    """The source itself stopped answering, so what it said was up is now unknown.

    Its tunnels are not disconnected as far as anyone can tell.
    """
    lock_operation(session, operation_id)
    tunnels = session.scalars(
        select(Tunnel)
        .join(Observation, Observation.entity_id == Tunnel.id)
        .where(
            Observation.operation_id == operation_id,
            Observation.entity_type == EntityType.TUNNEL,
            Observation.source_kind == source.kind,
            Observation.source_ref == source.ref,
            Observation.missing_since.is_(None),
            Tunnel.state.in_((TunnelState.CONNECTED, TunnelState.REACHABLE)),
            Tunnel.review_status != ReviewStatus.REJECTED,
        )
    ).all()
    for tunnel in tunnels:
        report_state_change(session, tunnel, TunnelState.UNKNOWN, source, at)
    return len(tunnels)

