"""Operations: create, rename, archive, restore and delete."""
import uuid

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.events.bus import record_event
from app.ingest.reconcile import snapshot_of
from app.models.event import Event, EventSource
from app.models.operation import Operation, OperationStatus
from app.repositories.operation import OperationRepository
from app.schemas.operation import (
    DeletedOperationRead,
    OperationCreate,
    OperationDelete,
    OperationRead,
    OperationUpdate,
    ScopeCheck,
    ScopeReport,
)
from app.services import engagement
from app.services import operation_lifecycle as lifecycle

router = APIRouter(prefix="/operations", tags=["operations"])


def _get(db: Session, operation_id: uuid.UUID) -> Operation:
    operation = OperationRepository(db).get(operation_id)
    if operation is None:
        raise HTTPException(status_code=404, detail="Operation not found")
    return operation


@router.post("", response_model=OperationRead, status_code=201)
def create_operation(payload: OperationCreate, db: Session = Depends(get_db, scope="function")) -> OperationRead:
    try:
        engagement.check_dates(payload.starts_on, payload.ends_on)
    except engagement.EngagementError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    operation = OperationRepository(db).create(**payload.model_dump())
    record_event(
        db,
        operation_id=operation.id,
        event_type="operation_created",
        source=EventSource.USER,
        about=operation,
        payload={"name": operation.name, "record": snapshot_of(operation)},
    )
    return OperationRead.model_validate(operation)


@router.get("", response_model=list[OperationRead])
def list_operations(db: Session = Depends(get_db, scope="function")) -> list[OperationRead]:
    repo = OperationRepository(db)
    return [OperationRead.model_validate(o) for o in repo.list()]


@router.get("/deleted", response_model=list[DeletedOperationRead])
def list_deleted_operations(db: Session = Depends(get_db, scope="function")) -> list[DeletedOperationRead]:
    """Newest first. Read back from the event log, which outlives them."""
    deletions = db.scalars(
        select(Event).where(Event.event_type == "operation_deleted").order_by(Event.id.desc())
    )
    return [
        DeletedOperationRead(
            operation_id=event.operation_id,
            name=event.payload.get("name"),
            deleted_at=event.occurred_at,
            deleted_by=event.actor,
            history_kept=event.payload["history_kept"],
            removed=event.payload["removed"],
        )
        for event in deletions
    ]


@router.get("/{operation_id}", response_model=OperationRead)
def get_operation(operation_id: uuid.UUID, db: Session = Depends(get_db, scope="function")) -> OperationRead:
    return OperationRead.model_validate(_get(db, operation_id))


@router.patch("/{operation_id}", response_model=OperationRead)
def update_operation(
    operation_id: uuid.UUID, payload: OperationUpdate, db: Session = Depends(get_db, scope="function")
) -> OperationRead:
    operation = _get(db, operation_id)
    lifecycle.lock(db, operation)
    try:
        # Renamed first, so one request can rename and archive.
        if payload.name is not None:
            lifecycle.rename(db, operation, payload.name)
        # Restored before, or archived after, so the details can go with either.
        if payload.status is OperationStatus.ACTIVE:
            lifecycle.set_status(db, operation, payload.status)
        engagement.update_details(db, operation, payload.model_dump(exclude_unset=True))
        if payload.status is OperationStatus.ARCHIVED:
            lifecycle.set_status(db, operation, payload.status)
    except engagement.EngagementError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    except lifecycle.LifecycleError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    return OperationRead.model_validate(operation)


@router.get("/{operation_id}/scope", response_model=ScopeReport)
def get_scope(operation_id: uuid.UUID, db: Session = Depends(get_db, scope="function")) -> ScopeReport:
    """Which records are outside the engagement. Those not listed are inside it, or it has no ranges."""
    return engagement.report(db, _get(db, operation_id))


@router.get("/{operation_id}/scope/check", response_model=ScopeCheck)
def check_scope(
    operation_id: uuid.UUID,
    cidr: str = Query(max_length=64),
    exclusion: list[str] = Query(default=[], max_length=256),
    db: Session = Depends(get_db, scope="function"),
) -> ScopeCheck:
    """Whether a scan of a range would be refused, before asking for one."""
    operation = _get(db, operation_id)
    try:
        return engagement.check(operation, cidr, exclusion)
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error


@router.get("/{operation_id}/contents", response_model=dict[str, int])
def get_contents(operation_id: uuid.UUID, db: Session = Depends(get_db, scope="function")) -> dict[str, int]:
    """What deleting it would remove, counted by kind."""
    return lifecycle.contents(db, _get(db, operation_id).id)


@router.post("/{operation_id}/delete", status_code=204)
def delete_operation(
    operation_id: uuid.UUID, payload: OperationDelete, db: Session = Depends(get_db, scope="function")
) -> None:
    """Permanent. Needs the operation archived and its exact name repeated."""
    operation = _get(db, operation_id)
    lifecycle.lock(db, operation)
    try:
        lifecycle.delete_operation(
            db, operation, confirm_name=payload.confirm_name, erase_history=payload.erase_history
        )
    except lifecycle.LifecycleError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
