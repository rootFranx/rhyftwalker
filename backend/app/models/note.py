"""Note: what an operator wrote about a record.

Kept apart from the record's own fields and from what sources report, so that a
remark is never mistaken for a finding.
"""
import uuid
from datetime import datetime
from typing import Optional

from sqlalchemy import DateTime, ForeignKey, Index, String, Text
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin


class Note(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "notes"
    __table_args__ = (Index("ix_notes_operation_id_entity_id", "operation_id", "entity_id"),)

    operation_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("operations.id", ondelete="CASCADE"), nullable=False
    )
    #: An EntityType. Plain text, so that another kind needs no migration.
    entity_type: Mapped[str] = mapped_column(String(16), nullable=False)
    # Not a foreign key, like that of an observation: it points at one of five tables.
    entity_id: Mapped[uuid.UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    author: Mapped[Optional[str]] = mapped_column(String(120))
    #: When its text was last changed. Moving it with a merge is no edit.
    edited_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
