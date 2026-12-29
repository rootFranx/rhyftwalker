"""Host CRUD, scoped to an operation."""
import uuid

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.api.v1.interfaces import add_interface
from app.api.v1.validation import apply_changes, require_operation, visible
from app.core.db import get_db
from app.events.bus import record_event
from app.ingest.reconcile import snapshot_of
from app.ingest.review import confirm_present_fields
from app.models.event import EventSource
from app.repositories.host import HostRepository
from app.schemas.host import HostCreate, HostRead, HostUpdate
from app.schemas.network import NetworkInterfaceCreate

router = APIRouter(prefix="/hosts", tags=["hosts"])


@router.post("", response_model=HostRead, status_code=201)
def create_host(payload: HostCreate, db: Session = Depends(get_db, scope="function")) -> HostRead:
    require_operation(db, payload.operation_id)
    repo = HostRepository(db)
    host = repo.create(
        operation_id=payload.operation_id,
        hostname=payload.hostname,
        primary_role=payload.primary_role,
        is_important=payload.is_important,
        evidence_source=payload.evidence_source,
    )
    confirm_present_fields(host)
    record_event(
        db,
        operation_id=host.operation_id,
        event_type="host_added",
        source=EventSource.USER,
        about=host,
        payload={"host_id": str(host.id), "hostname": host.hostname, "record": snapshot_of(host)},
    )
    if payload.ip_address is not None:
        add_interface(
            db, host,
            NetworkInterfaceCreate(
                host_id=host.id, network_id=payload.network_id, ip_address=payload.ip_address,
                interface_name=payload.interface_name,
            ),
        )  # fmt: skip
    return HostRead.model_validate(host)


@router.get("", response_model=list[HostRead])
def list_hosts(
    operation_id: uuid.UUID, include_rejected: bool = False, db: Session = Depends(get_db, scope="function")
) -> list[HostRead]:
    hosts = visible(HostRepository(db).list(operation_id=operation_id), include_rejected)
    return [HostRead.model_validate(h) for h in hosts]


@router.get("/{host_id}", response_model=HostRead)
def get_host(host_id: uuid.UUID, db: Session = Depends(get_db, scope="function")) -> HostRead:
    repo = HostRepository(db)
    host = repo.get(host_id)
    if host is None:
        raise HTTPException(status_code=404, detail="Host not found")
    return HostRead.model_validate(host)


@router.patch("/{host_id}", response_model=HostRead)
def update_host(host_id: uuid.UUID, payload: HostUpdate, db: Session = Depends(get_db, scope="function")) -> HostRead:
    host = HostRepository(db).get(host_id)
    if host is None:
        raise HTTPException(status_code=404, detail="Host not found")
    changed = apply_changes(host, payload.model_dump(exclude_unset=True))
    if changed:
        record_event(
            db,
            operation_id=host.operation_id,
            event_type="host_updated",
            source=EventSource.USER,
            about=host,
            payload={"host_id": str(host.id), "hostname": host.hostname, **changed},
        )
    return HostRead.model_validate(host)
