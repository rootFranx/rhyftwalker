"""Networks and the host interfaces that join them.

Two networks with the same or overlapping CIDR are always separate records:
the same private range routinely exists behind different pivots, so nothing
here de-duplicates or merges by address.
"""
import ipaddress
import uuid

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.api.v1.validation import apply_changes, require_in_operation, require_operation, visible
from app.core.db import get_db
from app.events.bus import record_event
from app.ingest.reconcile import snapshot_of
from app.ingest.review import confirm_present_fields
from app.models.event import EventSource
from app.models.host import Host
from app.models.network import Network
from app.repositories.network import NetworkInterfaceRepository, NetworkRepository
from app.schemas.network import (
    NetworkCreate,
    NetworkInterfaceCreate,
    NetworkInterfaceRead,
    NetworkInterfaceUpdate,
    NetworkRead,
    NetworkUpdate,
)

router = APIRouter(tags=["networks"])


@router.post("/networks", response_model=NetworkRead, status_code=201)
def create_network(payload: NetworkCreate, db: Session = Depends(get_db, scope="function")) -> NetworkRead:
    require_operation(db, payload.operation_id)
    network = NetworkRepository(db).create(**payload.model_dump())
    confirm_present_fields(network)
    record_event(
        db,
        operation_id=network.operation_id,
        event_type="network_added",
        source=EventSource.USER,
        about=network,
        payload={
            "network_id": str(network.id),
            "cidr": network.cidr,
            "label": network.label,
            "record": snapshot_of(network),
        },
    )
    return NetworkRead.model_validate(network)


@router.get("/networks", response_model=list[NetworkRead])
def list_networks(
    operation_id: uuid.UUID, include_rejected: bool = False, db: Session = Depends(get_db, scope="function")
) -> list[NetworkRead]:
    networks = visible(NetworkRepository(db).list(operation_id=operation_id), include_rejected)
    return [NetworkRead.model_validate(n) for n in networks]


@router.get("/networks/{network_id}", response_model=NetworkRead)
def get_network(network_id: uuid.UUID, db: Session = Depends(get_db, scope="function")) -> NetworkRead:
    network = NetworkRepository(db).get(network_id)
    if network is None:
        raise HTTPException(status_code=404, detail="Network not found")
    return NetworkRead.model_validate(network)


@router.patch("/networks/{network_id}", response_model=NetworkRead)
def update_network(
    network_id: uuid.UUID, payload: NetworkUpdate, db: Session = Depends(get_db, scope="function")
) -> NetworkRead:
    network = NetworkRepository(db).get(network_id)
    if network is None:
        raise HTTPException(status_code=404, detail="Network not found")
    changed = apply_changes(network, payload.model_dump(exclude_unset=True))
    if changed:
        record_event(
            db,
            operation_id=network.operation_id,
            event_type="network_updated",
            source=EventSource.USER,
            about=network,
            payload={"network_id": str(network.id), **changed},
        )
    return NetworkRead.model_validate(network)


def _require_matching_network(
    db: Session, network_id: uuid.UUID, operation_id: uuid.UUID, ip_address: str
) -> None:
    network = require_in_operation(db, Network, network_id, operation_id, "Network")
    if ipaddress.ip_address(ip_address) not in ipaddress.ip_network(network.cidr, strict=False):
        raise HTTPException(status_code=422, detail=f"{ip_address} is not inside {network.cidr}")


@router.post("/network-interfaces", response_model=NetworkInterfaceRead, status_code=201)
def create_network_interface(
    payload: NetworkInterfaceCreate, db: Session = Depends(get_db, scope="function")
) -> NetworkInterfaceRead:
    host = db.get(Host, payload.host_id)
    if host is None:
        raise HTTPException(status_code=404, detail="Host not found")
    if payload.network_id is not None:
        _require_matching_network(db, payload.network_id, host.operation_id, payload.ip_address)
    interface = NetworkInterfaceRepository(db).create(**payload.model_dump())
    confirm_present_fields(interface)
    record_event(
        db,
        operation_id=host.operation_id,
        event_type="interface_added",
        source=EventSource.USER,
        about=interface,
        payload={
            "interface_id": str(interface.id),
            "host_id": str(host.id),
            "network_id": str(interface.network_id) if interface.network_id else None,
            "ip_address": interface.ip_address,
            "record": snapshot_of(interface),
        },
    )
    return NetworkInterfaceRead.model_validate(interface)


@router.get("/network-interfaces", response_model=list[NetworkInterfaceRead])
def list_network_interfaces(
    operation_id: uuid.UUID, include_rejected: bool = False, db: Session = Depends(get_db, scope="function")
) -> list[NetworkInterfaceRead]:
    interfaces = visible(
        NetworkInterfaceRepository(db).list_for_operation(operation_id), include_rejected
    )
    return [NetworkInterfaceRead.model_validate(i) for i in interfaces]


@router.patch("/network-interfaces/{interface_id}", response_model=NetworkInterfaceRead)
def update_network_interface(
    interface_id: uuid.UUID, payload: NetworkInterfaceUpdate, db: Session = Depends(get_db, scope="function")
) -> NetworkInterfaceRead:
    interface = NetworkInterfaceRepository(db).get(interface_id)
    if interface is None:
        raise HTTPException(status_code=404, detail="Network interface not found")
    operation_id = interface.host.operation_id
    changes = payload.model_dump(exclude_unset=True)
    if changes.get("network_id") is not None:
        _require_matching_network(db, changes["network_id"], operation_id, interface.ip_address)
    changed = apply_changes(interface, changes)
    if changed:
        record_event(
            db,
            operation_id=operation_id,
            event_type="interface_updated",
            source=EventSource.USER,
            about=interface,
            payload={
                "interface_id": str(interface.id),
                "host_id": str(interface.host_id),
                **changed,
            },
        )
    return NetworkInterfaceRead.model_validate(interface)
