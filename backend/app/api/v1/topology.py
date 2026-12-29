"""How the operator arranged the topology. See app.models.topology."""
import uuid

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.models.operation import Operation
from app.models.topology import TopologyLayout
from app.schemas.topology import LayoutRead, LayoutUpdate

router = APIRouter(prefix="/operations", tags=["topology"])


def _require(db: Session, operation_id: uuid.UUID) -> None:
    if db.get(Operation, operation_id) is None:
        raise HTTPException(status_code=404, detail="Operation not found")


@router.get("/{operation_id}/layout", response_model=LayoutRead)
def get_layout(operation_id: uuid.UUID, db: Session = Depends(get_db, scope="function")) -> LayoutRead:
    _require(db, operation_id)
    layout = db.get(TopologyLayout, operation_id)
    return LayoutRead.model_validate(layout) if layout else LayoutRead(pins={}, folded=None, camera=None)


@router.patch("/{operation_id}/layout", response_model=LayoutRead)
def save_layout(
    operation_id: uuid.UUID, payload: LayoutUpdate, db: Session = Depends(get_db, scope="function")
) -> LayoutRead:
    _require(db, operation_id)
    # Two windows may save the first arrangement at the same moment.
    db.execute(insert(TopologyLayout).values(operation_id=operation_id).on_conflict_do_nothing())
    layout = db.get_one(TopologyLayout, operation_id, with_for_update=True, populate_existing=True)
    for name, value in payload.model_dump(mode="json", exclude_unset=True).items():
        setattr(layout, name, value)
    db.flush()
    return LayoutRead.model_validate(layout)
