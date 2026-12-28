"""Reference checks shared by the write endpoints.

A referenced record that does not exist is a 404; one that exists but
belongs to another operation is a 422. Without these, the first surfaced as
an unhandled foreign-key error and the second silently linked operations.
"""
import uuid
from typing import Any

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.events.bus import require_active
from app.ingest.reconcile import jsonable
from app.ingest.review import confirm_changed_fields
from app.models.base import Base
from app.models.operation import Operation
from app.models.provenance import ReviewStatus


def require_operation(db: Session, operation_id: uuid.UUID) -> None:
    if db.get(Operation, operation_id) is None:
        raise HTTPException(status_code=404, detail="Operation not found")
    require_active(db, operation_id)


def require_in_operation(
    db: Session, model: type[Base], id_: uuid.UUID, operation_id: uuid.UUID, label: str
) -> Any:
    obj: Any = db.get(model, id_)
    if obj is None:
        raise HTTPException(status_code=404, detail=f"{label} not found")
    if obj.operation_id != operation_id:
        raise HTTPException(status_code=422, detail=f"{label} belongs to a different operation")
    return obj


def apply_changes(obj: Base, changes: dict[str, Any]) -> dict[str, Any]:
    """Set only the fields that differ and return them with what they replaced,
    for the audit event. Empty if nothing differs.

    A field an operator sets is theirs from then on: no source overwrites it."""
    changed = {key: value for key, value in changes.items() if getattr(obj, key) != value}
    if not changed:
        return {}
    previous = {key: jsonable(getattr(obj, key)) for key in changed}
    for key, value in changed.items():
        setattr(obj, key, value)
    confirm_changed_fields(obj, changed)
    return {
        "changes": {key: jsonable(value) for key, value in changed.items()},
        "previous": previous,
    }


def visible(records: list[Any], include_rejected: bool) -> list[Any]:
    """Rejected records are kept, so they are not rediscovered, but not shown."""
    return [r for r in records if include_rejected or r.review_status is not ReviewStatus.REJECTED]
