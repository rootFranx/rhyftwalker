"""Operation CRUD."""
import uuid

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.events.bus import record_event
from app.models.event import EventSource
from app.repositories.operation import OperationRepository
from app.schemas.operation import OperationCreate, OperationRead

router = APIRouter(prefix="/operations", tags=["operations"])


@router.post("", response_model=OperationRead, status_code=201)
def create_operation(payload: OperationCreate, db: Session = Depends(get_db)) -> OperationRead:
    repo = OperationRepository(db)
    operation = repo.create(name=payload.name, scope_definition=payload.scope_definition)
    record_event(
        db,
        operation_id=operation.id,
        event_type="operation_created",
        source=EventSource.USER,
        payload={"name": operation.name},
    )
    return OperationRead.model_validate(operation)


@router.get("", response_model=list[OperationRead])
def list_operations(db: Session = Depends(get_db)) -> list[OperationRead]:
    repo = OperationRepository(db)
    return [OperationRead.model_validate(o) for o in repo.list()]


@router.get("/{operation_id}", response_model=OperationRead)
def get_operation(operation_id: uuid.UUID, db: Session = Depends(get_db)) -> OperationRead:
    repo = OperationRepository(db)
    operation = repo.get(operation_id)
    if operation is None:
        raise HTTPException(status_code=404, detail="Operation not found")
    return OperationRead.model_validate(operation)
