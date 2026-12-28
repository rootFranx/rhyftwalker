"""Reference checks shared by the write endpoints.

A referenced record that does not exist is a 404; one that exists but
belongs to another operation is a 422. Without these, the first surfaced as
an unhandled foreign-key error and the second silently linked operations.
"""
import uuid
from typing import Any

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.models.base import Base
from app.models.operation import Operation


def require_operation(db: Session, operation_id: uuid.UUID) -> None:
    if db.get(Operation, operation_id) is None:
        raise HTTPException(status_code=404, detail="Operation not found")


def require_in_operation(
    db: Session, model: type[Base], id_: uuid.UUID, operation_id: uuid.UUID, label: str
) -> Any:
    obj = db.get(model, id_)
    if obj is None:
        raise HTTPException(status_code=404, detail=f"{label} not found")
    if obj.operation_id != operation_id:
        raise HTTPException(status_code=422, detail=f"{label} belongs to a different operation")
    return obj


def apply_changes(obj: Base, changes: dict[str, Any]) -> dict[str, Any]:
    """Set only the fields that differ and return them, for the audit event."""
    changed = {key: value for key, value in changes.items() if getattr(obj, key) != value}
    for key, value in changed.items():
        setattr(obj, key, value)
    return changed
