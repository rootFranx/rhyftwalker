"""Lines of a host's routing table, reported by a tool or entered by hand.

A route entered by hand is worth as much to the route engine as a reported one.
What makes no sense for any system is refused here. A route that is merely
incomplete is recorded, and route analysis says what it still lacks.
"""
import ipaddress
import uuid
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.v1.validation import apply_changes, require_in_operation
from app.core.db import get_db
from app.events.bus import require_active
from app.ingest.reconcile import lock_operation, record_entity_event, snapshot_of
from app.ingest.review import confirm_present_fields
from app.models.event import EventSource
from app.models.host import Host, NetworkInterface
from app.models.network import Network
from app.models.provenance import EntityType, Observation, ReviewStatus
from app.models.routing import RoutingEntry
from app.models.tunnel import Tunnel
from app.routing.facts import carries_routes
from app.schemas.routing import RoutingEntryCreate, RoutingEntryRead, RoutingEntryUpdate

router = APIRouter(prefix="/routing-entries", tags=["routing entries"])

#: What makes one line of a table another line than the next.
_IDENTITY = ("destination", "gateway", "interface_name", "tunnel_id", "protocol")


def _refuse(detail: str, status: int = 422) -> HTTPException:
    return HTTPException(status_code=status, detail=detail)


def _check(db: Session, host: Host, entry: dict[str, Any], given: set[str]) -> None:
    """`entry` is all of it, `given` the fields being set. A value that came from a
    tool is not questioned while something else is edited."""
    destination: Any = ipaddress.ip_network(entry["destination"])
    if not (entry["gateway"] or entry["tunnel_id"] or entry["interface_name"]):
        raise _refuse("Say where it goes: a gateway, a tunnel or an interface.")
    if entry["gateway"] and entry["tunnel_id"] and given & {"gateway", "tunnel_id"}:
        raise _refuse("A route goes to a gateway or into a tunnel, not both.")
    if entry["gateway"] and given & {"gateway", "destination"}:
        if ipaddress.ip_address(entry["gateway"]).version != destination.version:
            raise _refuse("The gateway and the destination have to be of the same IP version.")
        own = select(NetworkInterface.id).where(
            NetworkInterface.host_id == host.id,
            NetworkInterface.ip_address == entry["gateway"],
            NetworkInterface.review_status != ReviewStatus.REJECTED,
        )
        if db.scalars(own).first() is not None:
            raise _refuse(f"{entry['gateway']} is an address of this very host.")
    if entry["tunnel_id"] and "tunnel_id" in given:
        tunnel = require_in_operation(db, Tunnel, entry["tunnel_id"], host.operation_id, "Tunnel")
        if tunnel.source_host_id != host.id:
            raise _refuse("This tunnel does not start at this host, so the host cannot send anything into it.")
        if not carries_routes(tunnel):
            raise _refuse("This tunnel forwards a single port, so it cannot carry a route.")
    if entry["network_id"] and given & {"network_id", "destination"}:
        network = require_in_operation(db, Network, entry["network_id"], host.operation_id, "Network")
        range_: Any = ipaddress.ip_network(network.cidr)
        if range_.version != destination.version or not range_.overlaps(destination):
            raise _refuse(f"A route to {destination} cannot lead to {network.cidr}.")


def _check_unique(db: Session, host: Host, entry: dict[str, Any], own: uuid.UUID | None = None) -> None:
    same = db.scalars(
        select(RoutingEntry).where(
            RoutingEntry.host_id == host.id, *(getattr(RoutingEntry, name) == entry[name] for name in _IDENTITY)
        )
    ).all()
    for other in same:
        if other.id != own:
            rejected = other.review_status is ReviewStatus.REJECTED
            how = " and rejected. Accept it again instead" if rejected else ""
            raise _refuse(f"This route is already recorded on this host{how}.", 409)


def _host_of(db: Session, host_id: uuid.UUID) -> Host:
    host = db.get(Host, host_id)
    if host is None:
        raise _refuse("Host not found", 404)
    require_active(db, host.operation_id)
    # So that two of the same cannot be added at once, by hand or by a tool.
    lock_operation(db, host.operation_id)
    return host


@router.get("", response_model=list[RoutingEntryRead])
def list_routing_entries(
    operation_id: uuid.UUID, include_rejected: bool = False, db: Session = Depends(get_db, scope="function")
) -> list[RoutingEntryRead]:
    stmt = (
        select(RoutingEntry)
        .join(Host, RoutingEntry.host_id == Host.id)
        .where(Host.operation_id == operation_id)
        .order_by(RoutingEntry.created_at, RoutingEntry.id)
    )
    if not include_rejected:
        stmt = stmt.where(RoutingEntry.review_status != ReviewStatus.REJECTED)
    return [RoutingEntryRead.model_validate(item) for item in db.scalars(stmt)]


@router.post("", response_model=RoutingEntryRead, status_code=201)
def create_routing_entry(
    payload: RoutingEntryCreate, db: Session = Depends(get_db, scope="function")
) -> RoutingEntryRead:
    host = _host_of(db, payload.host_id)
    values = payload.model_dump()
    _check(db, host, values, set(values))
    _check_unique(db, host, values)
    entry = RoutingEntry(**values, review_status=ReviewStatus.CONFIRMED)
    confirm_present_fields(entry)
    db.add(entry)
    db.flush()
    record_entity_event(
        db, host.operation_id, "route_added", EntityType.ROUTE, entry, EventSource.USER,
        host_id=str(host.id), record=snapshot_of(entry),
    )  # fmt: skip
    return RoutingEntryRead.model_validate(entry)


@router.patch("/{entry_id}", response_model=RoutingEntryRead)
def update_routing_entry(
    entry_id: uuid.UUID, payload: RoutingEntryUpdate, db: Session = Depends(get_db, scope="function")
) -> RoutingEntryRead:
    entry = db.get(RoutingEntry, entry_id)
    if entry is None:
        raise _refuse("Route not found", 404)
    host = _host_of(db, entry.host_id)
    db.refresh(entry)
    changes = payload.model_dump(exclude_unset=True)
    given = {name for name, value in changes.items() if getattr(entry, name) != value}
    if "destination" in given:
        source = db.scalars(select(Observation.source_name).where(Observation.entity_id == entry.id)).first()
        if source is not None:
            # The source knows it by its destination and would go on reporting the old one.
            raise _refuse(f"{source} reported this route to {entry.destination}. Reject it, and record the right one.", 409)
    whole = {column.key: getattr(entry, column.key) for column in RoutingEntry.__mapper__.column_attrs} | changes
    _check(db, host, whole, given)
    if given & set(_IDENTITY):
        _check_unique(db, host, whole, entry.id)
    changed = apply_changes(entry, changes)
    if changed:
        db.flush()
        record_entity_event(
            db, host.operation_id, "route_updated", EntityType.ROUTE, entry, EventSource.USER,
            host_id=str(host.id), **changed,
        )  # fmt: skip
    return RoutingEntryRead.model_validate(entry)
