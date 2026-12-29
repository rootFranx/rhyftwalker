"""Removing a record that should not have been made.

One rule for every kind of record: its own parts go with it, and anything else
that refers to it stops the removal until the operator deals with that first.
A record a tool or scan reported is never removed, because its evidence would go
with it and the next report would bring it back. Those are rejected instead.
"""
import uuid
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import delete, func, or_, select
from sqlalchemy.orm import Session

from app.ingest.reconcile import (
    MODELS,
    entity_name,
    lock_operation,
    record_entity_event,
    snapshot_of,
)
from app.ingest.review import operation_of
from app.models.dependency import Dependency
from app.models.discovery import DiscoveryScope
from app.models.event import EventSource
from app.models.host import Host, NetworkInterface
from app.models.integration import Integration
from app.models.network import Network
from app.models.note import Note
from app.models.provenance import EntityType, Observation
from app.models.routing import RoutingEntry
from app.models.tunnel import Tunnel


class RemovalError(Exception):
    """The record cannot be removed; the message says why."""


@dataclass
class RemovalPlan:
    name: str
    #: Its own parts, which go with it.
    parts: list[tuple[EntityType, Any]] = field(default_factory=list)
    #: How many notes on it and its parts go too.
    notes: int = 0
    #: Why it cannot be removed yet. Empty if it can.
    blockers: list[str] = field(default_factory=list)


def _count(number: int, one: str, many: str) -> str:
    return f"1 {one}" if number == 1 else f"{number} {many}"


def _on(records: list[tuple[EntityType, Any]]) -> Any:
    """The notes on any of these."""
    return or_(*((Note.entity_type == type_.value) & (Note.entity_id == item.id) for type_, item in records))


def plan_removal(session: Session, type_: EntityType, entity: Any) -> RemovalPlan:
    plan = RemovalPlan(name=entity_name(session, entity))

    def uses(model: Any, *conditions: Any) -> int:
        return len(session.scalars(select(model.id).where(or_(*conditions))).all())

    if isinstance(entity, Host):
        for part_type, model in ((EntityType.INTERFACE, NetworkInterface), (EntityType.ROUTE, RoutingEntry)):
            plan.parts += [(part_type, item) for item in session.scalars(select(model).where(model.host_id == entity.id))]
        if n := uses(Tunnel, Tunnel.source_host_id == entity.id, Tunnel.target_host_id == entity.id):
            plan.blockers.append(f"{_count(n, 'tunnel starts', 'tunnels start')} or end here. Remove those first.")
        if n := uses(Integration, Integration.host_id == entity.id):
            plan.blockers.append(f"{_count(n, 'connected tool runs', 'connected tools run')} on it. Disconnect first.")
    elif isinstance(entity, Network):
        if n := uses(NetworkInterface, NetworkInterface.network_id == entity.id):
            plan.blockers.append(f"{_count(n, 'interface is', 'interfaces are')} on it. Move or remove those first.")
        if n := uses(RoutingEntry, RoutingEntry.network_id == entity.id):
            plan.blockers.append(f"{_count(n, 'routing table entry leads', 'routing table entries lead')} to it.")
        if n := uses(DiscoveryScope, DiscoveryScope.network_id == entity.id):
            plan.blockers.append(f"{_count(n, 'range on it is', 'ranges on it are')} authorised for scanning. Withdraw that first.")
    elif isinstance(entity, Tunnel):
        if n := uses(
            Dependency, Dependency.dependent_tunnel_id == entity.id, Dependency.depends_on_tunnel_id == entity.id
        ):
            plan.blockers.append(f"{_count(n, 'dependency uses', 'dependencies use')} it. Remove those first.")
        if n := uses(RoutingEntry, RoutingEntry.tunnel_id == entity.id):
            plan.blockers.append(f"{_count(n, 'routing table entry goes', 'routing table entries go')} through it.")

    own = [(type_, entity), *plan.parts]
    plan.notes = session.scalar(select(func.count()).select_from(Note).where(_on(own))) or 0
    sources = session.execute(
        select(Observation.source_name)
        .where(or_(*((Observation.entity_type == t) & (Observation.entity_id == e.id) for t, e in own)))
        .distinct()
        .order_by(Observation.source_name)
    ).scalars().all()
    if sources:
        what = "it" if type_ is not EntityType.HOST else "it or its interfaces"
        plan.blockers.append(
            f"{', '.join(sources)} reported {what}, so removing it would lose that evidence. Reject it instead."
        )
    return plan


def remove_record(session: Session, type_: EntityType, entity: Any) -> None:
    operation_id = operation_of(session, entity)
    lock_operation(session, operation_id)
    # Nothing new can refer to it from here on, so the check below still holds
    # when the row goes. Without this a tunnel made meanwhile would vanish too.
    model = MODELS[type_]
    if session.execute(select(model.id).where(model.id == entity.id).with_for_update()).first() is None:
        raise RemovalError("This record has already been removed.")
    plan = plan_removal(session, type_, entity)
    if plan.blockers:
        raise RemovalError(" ".join(plan.blockers))
    record_entity_event(
        session, operation_id, "record_removed", type_, entity, EventSource.USER,
        record=snapshot_of(entity),
        also_removed=[
            {
                "entity_type": part_type.value,
                "entity_id": str(part.id),
                "name": entity_name(session, part),
                "record": snapshot_of(part),
            }
            for part_type, part in plan.parts
        ],
        notes_removed=plan.notes,
    )  # fmt: skip
    session.execute(delete(Note).where(_on([(type_, entity), *plan.parts])))
    session.delete(entity)
    session.flush()


def find_record(session: Session, type_: EntityType, id_: uuid.UUID) -> Any:
    return session.get(MODELS[type_], id_)
