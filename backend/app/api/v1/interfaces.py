"""Recording an interface, alone or together with its host."""
import ipaddress
import uuid

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.api.v1.validation import require_in_operation
from app.events.bus import record_event
from app.ingest.reconcile import snapshot_of
from app.ingest.review import confirm_present_fields
from app.models.event import EventSource
from app.models.host import Host, NetworkInterface
from app.models.network import Network
from app.repositories.network import NetworkInterfaceRepository
from app.schemas.network import NetworkInterfaceCreate


def require_matching_network(
    db: Session, network_id: uuid.UUID, operation_id: uuid.UUID, ip_address: str
) -> None:
    network = require_in_operation(db, Network, network_id, operation_id, "Network")
    if ipaddress.ip_address(ip_address) not in ipaddress.ip_network(network.cidr, strict=False):
        raise HTTPException(status_code=422, detail=f"{ip_address} is not inside {network.cidr}")


def add_interface(db: Session, host: Host, payload: NetworkInterfaceCreate) -> NetworkInterface:
    if payload.network_id is not None:
        require_matching_network(db, payload.network_id, host.operation_id, payload.ip_address)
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
    return interface
