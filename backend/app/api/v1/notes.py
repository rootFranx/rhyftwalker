"""What operators wrote about records."""
import uuid
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.events.bus import ACTOR
from app.ingest.reconcile import MODELS, lock_operation, record_entity_event
from app.ingest.review import operation_of
from app.models.event import EventSource
from app.models.note import Note
from app.models.provenance import EntityType
from app.schemas.note import NoteCreate, NoteRead, NoteUpdate

router = APIRouter(prefix="/notes", tags=["notes"])


def _log(db: Session, event_type: str, note: Note, entity: Any) -> None:
    """The log cannot be corrected, so it says that there was a note, never what it said."""
    record_entity_event(
        db, note.operation_id, event_type, EntityType(note.entity_type), entity, EventSource.USER, note_id=str(note.id)
    )


def _find(db: Session, note_id: uuid.UUID) -> tuple[Note, Any]:
    note = db.get(Note, note_id, with_for_update=True)
    if note is None:
        raise HTTPException(status_code=404, detail="Note not found")
    return note, db.get(MODELS[EntityType(note.entity_type)], note.entity_id)


@router.get("", response_model=list[NoteRead])
def list_notes(operation_id: uuid.UUID, db: Session = Depends(get_db, scope="function")) -> list[NoteRead]:
    """All of them, oldest first."""
    notes = db.scalars(select(Note).where(Note.operation_id == operation_id).order_by(Note.created_at, Note.id))
    return [NoteRead.model_validate(note) for note in notes]


@router.post("", response_model=NoteRead, status_code=201)
def add_note(payload: NoteCreate, db: Session = Depends(get_db, scope="function")) -> NoteRead:
    missing = HTTPException(status_code=404, detail=f"{payload.entity_type.value.capitalize()} not found")
    model = MODELS[payload.entity_type]
    entity = db.get(model, payload.entity_id)
    if entity is None:
        raise missing
    # Holds off a removal or merge, which would leave the note about nothing.
    lock_operation(db, operation_of(db, entity))
    entity = db.scalars(select(model).where(model.id == payload.entity_id).execution_options(populate_existing=True)).first()
    if entity is None:
        raise missing
    note = Note(
        operation_id=operation_of(db, entity),
        entity_type=payload.entity_type.value,
        entity_id=payload.entity_id,
        body=payload.body,
        author=db.info.get(ACTOR),
    )
    db.add(note)
    db.flush()
    _log(db, "note_added", note, entity)
    return NoteRead.model_validate(note)


@router.patch("/{note_id}", response_model=NoteRead)
def change_note(note_id: uuid.UUID, payload: NoteUpdate, db: Session = Depends(get_db, scope="function")) -> NoteRead:
    note, entity = _find(db, note_id)
    if note.body != payload.body:
        note.body = payload.body
        note.edited_at = datetime.now(timezone.utc)
        db.flush()
        _log(db, "note_changed", note, entity)
    return NoteRead.model_validate(note)


@router.delete("/{note_id}", status_code=204)
def remove_note(note_id: uuid.UUID, db: Session = Depends(get_db, scope="function")) -> None:
    note, entity = _find(db, note_id)
    _log(db, "note_removed", note, entity)
    db.delete(note)
