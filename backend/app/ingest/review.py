"""What an operator can decide about records a source reported."""
import uuid
from typing import Any

from sqlalchemy import or_, select, update
from sqlalchemy.orm import Session

from app.ingest.reconcile import (
    MODELS,
    is_blank,
    jsonable,
    lock_operation,
    record_entity_event,
    snapshot_of,
)
from app.models.dependency import Dependency
from app.models.discovery import DiscoveryScope
from app.models.event import EventSource
from app.models.host import Host, HostRole, NetworkInterface
from app.models.integration import Integration
from app.models.network import Network
from app.models.note import Note
from app.models.provenance import EntityType, Observation, ReviewStatus
from app.models.routing import RoutingEntry
from app.models.tunnel import Tunnel, TunnelType

#: Fields that become the operator's word once set or accepted by them.
CONFIRMABLE: dict[type, tuple[str, ...]] = {
    Host: ("hostname", "primary_role"),
    Network: ("label",),
    NetworkInterface: ("network_id", "interface_name", "mac_address"),
    Tunnel: ("source_host_id", "target_host_id", "tunnel_type", "listener_port", "listener_protocol",
             "listener_address", "forwards_to"),  # fmt: skip
    RoutingEntry: ("gateway", "interface_name", "metric", "network_id", "tunnel_id", "protocol"),
}


class ReviewError(Exception):
    """The decision cannot be carried out; the message says why."""


def confirm_present_fields(entity: Any) -> None:
    entity.confirmed_fields = [
        name for name in CONFIRMABLE[type(entity)] if not is_blank(getattr(entity, name))
    ]


def confirm_changed_fields(entity: Any, changed: dict[str, Any]) -> None:
    """After an edit: a value set is confirmed, a value cleared is open again."""
    confirmed = set(entity.confirmed_fields)
    for name in CONFIRMABLE[type(entity)]:
        if name in changed:
            (confirmed.discard if is_blank(changed[name]) else confirmed.add)(name)
    if confirmed != set(entity.confirmed_fields):
        entity.confirmed_fields = sorted(confirmed)


def operation_of(session: Session, entity: Any) -> uuid.UUID:
    if isinstance(entity, (NetworkInterface, RoutingEntry)):
        entity = session.get(Host, entity.host_id)
    operation_id: uuid.UUID = entity.operation_id
    return operation_id


def _attached_to(session: Session, host: Host) -> list[tuple[EntityType, Any]]:
    """Records that make no sense without this host."""
    interfaces = select(NetworkInterface).where(NetworkInterface.host_id == host.id)
    routes = select(RoutingEntry).where(RoutingEntry.host_id == host.id)
    tunnels = select(Tunnel).where(
        or_(Tunnel.source_host_id == host.id, Tunnel.target_host_id == host.id)
    )
    return [
        *((EntityType.INTERFACE, item) for item in session.scalars(interfaces)),
        *((EntityType.ROUTE, item) for item in session.scalars(routes)),
        *((EntityType.TUNNEL, item) for item in session.scalars(tunnels)),
    ]


def accept(session: Session, type_: EntityType, entity: Any) -> bool:
    """Vouch for a record and its present values. False if already accepted."""
    if entity.review_status is ReviewStatus.CONFIRMED:
        return False
    if entity.review_status is ReviewStatus.REJECTED and isinstance(entity, Host):
        for _, child in _attached_to(session, entity):
            if child.review_status is ReviewStatus.REJECTED:
                child.review_status = ReviewStatus.DISCOVERED
    entity.review_status = ReviewStatus.CONFIRMED
    confirm_present_fields(entity)
    session.flush()
    operation_id = operation_of(session, entity)
    record_entity_event(session, operation_id, "record_accepted", type_, entity, EventSource.USER)
    return True


def reject(session: Session, type_: EntityType, entity: Any) -> bool:
    """Hide a record and keep it hidden when it is seen again."""
    if entity.review_status is ReviewStatus.REJECTED:
        return False
    children = _attached_to(session, entity) if isinstance(entity, Host) else []
    tunnel_ids = [item.id for kind, item in children if kind is EntityType.TUNNEL]
    if isinstance(entity, Tunnel):
        tunnel_ids.append(entity.id)
    if isinstance(entity, Host):
        if any(child.review_status is ReviewStatus.CONFIRMED for _, child in children):
            raise ReviewError(
                "This host has accepted interfaces, routes or tunnels. Reject those first."
            )
        if session.scalars(select(Integration.id).where(Integration.host_id == entity.id)).first():
            raise ReviewError("An integration runs on this host. Remove the integration first.")
    if isinstance(entity, Network) and session.scalars(
        select(DiscoveryScope.id).where(DiscoveryScope.network_id == entity.id)
    ).first():
        raise ReviewError("This network is a discovery scope. Remove the scope first.")
    if tunnel_ids and session.scalars(
        select(Dependency.id).where(
            or_(
                Dependency.dependent_tunnel_id.in_(tunnel_ids),
                Dependency.depends_on_tunnel_id.in_(tunnel_ids),
            )
        )
    ).first():
        raise ReviewError("A recorded dependency uses this tunnel, so it cannot be rejected.")
    for _, child in children:
        child.review_status = ReviewStatus.REJECTED
    entity.review_status = ReviewStatus.REJECTED
    session.flush()
    operation_id = operation_of(session, entity)
    record_entity_event(session, operation_id, "record_rejected", type_, entity, EventSource.USER)
    return True


def settle_conflict(session: Session, observation: Observation, field: str, use_reported: bool) -> None:
    conflict = observation.conflicts.get(field)
    if conflict is None:
        raise ReviewError("This difference is no longer reported.")
    entity: Any = session.get(MODELS[observation.entity_type], observation.entity_id)
    if use_reported:
        value: Any = conflict["reported"]
        if field.endswith("_id"):
            value = uuid.UUID(value)
        elif field == "primary_role":
            value = HostRole(value)
        elif field == "tunnel_type":
            value = TunnelType(value)
        setattr(entity, field, value)
        observation.conflicts = {k: v for k, v in observation.conflicts.items() if k != field}
    else:
        observation.conflicts = {**observation.conflicts, field: {**conflict, "dismissed": True}}
    entity.confirmed_fields = sorted({*entity.confirmed_fields, field})
    session.flush()
    record_entity_event(
        session,
        observation.operation_id,
        "conflict_settled",
        observation.entity_type,
        entity,
        EventSource.USER,
        field=field,
        kept="reported" if use_reported else "recorded",
        value=jsonable(getattr(entity, field)),
        source_name=observation.source_name,
    )


def _move_evidence(session: Session, type_: EntityType, old: uuid.UUID, new: uuid.UUID) -> None:
    """What sources and operators said about a record goes on being said about the one that is kept."""
    session.execute(
        update(Observation)
        .where(Observation.entity_type == type_, Observation.entity_id == old)
        .values(entity_id=new)
    )
    session.execute(
        update(Note).where(Note.entity_type == type_.value, Note.entity_id == old).values(entity_id=new)
    )


def _absorb(session: Session, type_: EntityType, keep: Any, duplicate: Any) -> None:
    """Fill what the kept record lacks, then remove the duplicate."""
    for name in CONFIRMABLE[type(keep)]:
        value = getattr(duplicate, name)
        if is_blank(getattr(keep, name)) and not is_blank(value):
            setattr(keep, name, value)
            if name in duplicate.confirmed_fields:
                keep.confirmed_fields = sorted({*keep.confirmed_fields, name})
    if duplicate.review_status is ReviewStatus.CONFIRMED:
        keep.review_status = ReviewStatus.CONFIRMED
    seen = [t for t in (keep.last_observed_at, duplicate.last_observed_at) if t is not None]
    keep.last_observed_at = max(seen, default=None)
    if duplicate.stale_since is None and duplicate.last_observed_at is not None:
        keep.stale_since = None
    _move_evidence(session, type_, duplicate.id, keep.id)
    session.flush()
    session.delete(duplicate)
    session.flush()


def merge_hosts(session: Session, keep: Host, duplicate: Host) -> None:
    lock_operation(session, keep.operation_id)
    between = session.scalars(
        select(Tunnel.id).where(
            Tunnel.source_host_id.in_((keep.id, duplicate.id)),
            Tunnel.target_host_id.in_((keep.id, duplicate.id)),
        )
    ).first()
    if between is not None:
        raise ReviewError("A tunnel runs between these two records, so they are different hosts.")
    name = duplicate.hostname or duplicate.observed_name or str(duplicate.id)
    merged_interfaces: list[dict[str, Any]] = []
    kept = {
        (i.ip_address, i.network_id): i
        for i in session.scalars(select(NetworkInterface).where(NetworkInterface.host_id == keep.id))
    }
    for item in session.scalars(
        select(NetworkInterface).where(NetworkInterface.host_id == duplicate.id)
    ).all():
        twin = kept.get((item.ip_address, item.network_id)) or kept.get((item.ip_address, None))
        if twin is not None:
            merged_interfaces.append(snapshot_of(item))
            _absorb(session, EntityType.INTERFACE, twin, item)
        else:
            item.host_id = keep.id
    for route in session.scalars(select(RoutingEntry).where(RoutingEntry.host_id == duplicate.id)):
        route.host_id = keep.id
    for tunnel in session.scalars(
        select(Tunnel).where(
            or_(Tunnel.source_host_id == duplicate.id, Tunnel.target_host_id == duplicate.id)
        )
    ):
        if tunnel.source_host_id == duplicate.id:
            tunnel.source_host_id = keep.id
        else:
            tunnel.target_host_id = keep.id
    for integration in session.scalars(
        select(Integration).where(Integration.host_id == duplicate.id)
    ):
        integration.host_id = keep.id
    keep.is_important = keep.is_important or duplicate.is_important
    if keep.observed_name is None:
        keep.observed_name = duplicate.observed_name
    session.flush()
    # Its interfaces have moved; without this the cascade would still delete them.
    session.expire(duplicate)
    session.expire(keep, ["interfaces"])
    duplicate_id = str(duplicate.id)
    merged_record = snapshot_of(duplicate)
    _absorb(session, EntityType.HOST, keep, duplicate)
    record_entity_event(
        session, keep.operation_id, "records_merged", EntityType.HOST, keep, EventSource.USER,
        merged_id=duplicate_id, merged_name=name, merged_record=merged_record,
        merged_interfaces=merged_interfaces,
    )  # fmt: skip


def merge_networks(session: Session, keep: Network, duplicate: Network) -> None:
    if keep.cidr != duplicate.cidr:
        raise ReviewError(f"{keep.cidr} and {duplicate.cidr} are different ranges.")
    lock_operation(session, keep.operation_id)
    name = f"{duplicate.label} ({duplicate.cidr})" if duplicate.label else duplicate.cidr
    # Merging two hosts leaves their addresses apart while the networks are. An address
    # that was rejected does not swallow one that was not.
    def same(item: NetworkInterface) -> tuple[uuid.UUID, str, bool]:
        return item.host_id, item.ip_address, item.review_status is ReviewStatus.REJECTED

    already = select(NetworkInterface).where(NetworkInterface.network_id == keep.id)
    kept = {same(item): item for item in session.scalars(already)}
    merged_interfaces: list[dict[str, Any]] = []
    for item in session.scalars(
        select(NetworkInterface).where(NetworkInterface.network_id == duplicate.id)
    ).all():
        twin = kept.get(same(item))
        if twin is not None:
            merged_interfaces.append(snapshot_of(item))
            _absorb(session, EntityType.INTERFACE, twin, item)
    referring: tuple[Any, ...] = (NetworkInterface, RoutingEntry, DiscoveryScope)
    for model in referring:
        users: list[Any] = list(session.scalars(select(model).where(model.network_id == duplicate.id)))
        for item in users:
            item.network_id = keep.id
    keep.is_target_scope = keep.is_target_scope or duplicate.is_target_scope
    session.flush()
    session.expire(duplicate)
    session.expire(keep, ["interfaces"])
    duplicate_id = str(duplicate.id)
    merged_record = snapshot_of(duplicate)
    _absorb(session, EntityType.NETWORK, keep, duplicate)
    record_entity_event(
        session, keep.operation_id, "records_merged", EntityType.NETWORK, keep, EventSource.USER,
        merged_id=duplicate_id, merged_name=name, merged_record=merged_record,
        merged_interfaces=merged_interfaces,
    )  # fmt: skip
