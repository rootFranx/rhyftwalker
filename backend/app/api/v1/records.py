"""Removing records. The rules are in app.services.removal."""
import uuid
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.ingest.reconcile import entity_name
from app.models.provenance import EntityType
from app.services.removal import RemovalError, find_record, plan_removal, remove_record

router = APIRouter(prefix="/records", tags=["records"])


class RemovalPart(BaseModel):
    type: EntityType
    id: uuid.UUID
    name: str


class RemovalPreview(BaseModel):
    name: str
    also_removes: list[RemovalPart]
    #: Notes on it and on what goes with it.
    notes: int
    blockers: list[str]


def _record(db: Session, type_: EntityType, record_id: uuid.UUID) -> Any:
    entity = find_record(db, type_, record_id)
    if entity is None:
        raise HTTPException(status_code=404, detail=f"{type_.value.capitalize()} not found")
    return entity


@router.get("/{record_type}/{record_id}/removal", response_model=RemovalPreview)
def preview_removal(
    record_type: EntityType, record_id: uuid.UUID, db: Session = Depends(get_db, scope="function")
) -> RemovalPreview:
    """What removing it would take with it, and what stands in the way."""
    plan = plan_removal(db, record_type, _record(db, record_type, record_id))
    return RemovalPreview(
        name=plan.name,
        also_removes=[
            RemovalPart(type=type_, id=item.id, name=entity_name(db, item)) for type_, item in plan.parts
        ],
        notes=plan.notes,
        blockers=plan.blockers,
    )


@router.delete("/{record_type}/{record_id}", status_code=204)
def delete_record(record_type: EntityType, record_id: uuid.UUID, db: Session = Depends(get_db, scope="function")) -> None:
    try:
        remove_record(db, record_type, _record(db, record_type, record_id))
    except RemovalError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
