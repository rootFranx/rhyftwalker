"""Event: the append-only log backing both the audit trail and the
future Operation Time Machine (Section 9 of the architecture review).

Deliberate deviation from "every entity uses a UUID primary key" (Section
6 of the master vision): Event.id is a plain auto-incrementing BigInteger,
not a UUID, because this table is fundamentally a sequence and UUIDs do
not order. That id is the "event identity" used, alongside occurred_at
(the source-reported time) and ingested_at (when Postgres received the
row), to resolve conflicting reports deterministically -- see
app.services.tunnel_state_service for where this is applied.
"""
import enum
import uuid
from datetime import datetime
from typing import Any, Optional

from sqlalchemy import BigInteger, DDL, DateTime, Enum as SAEnum, JSON, String, event, func
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, enum_values_callable


class EventSource(str, enum.Enum):
    ADAPTER = "adapter"
    USER = "user"
    SYSTEM = "system"


class Event(Base):
    __tablename__ = "events"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    # Not a foreign key: the log of a deleted operation is kept.
    operation_id: Mapped[uuid.UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False, index=True)
    event_type: Mapped[str] = mapped_column(String(100), nullable=False)
    payload: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    source: Mapped[EventSource] = mapped_column(
        SAEnum(EventSource, name="event_source", values_callable=enum_values_callable), nullable=False
    )
    #: Who asked for it: "operator" in the browser, or "token: name" for a script.
    #: Empty for background work, and for events older than this column.
    actor: Mapped[Optional[str]] = mapped_column(String(120))
    #: The record it is about, which may no longer exist.
    entity_type: Mapped[Optional[str]] = mapped_column(String(32))
    entity_id: Mapped[Optional[uuid.UUID]] = mapped_column(PGUUID(as_uuid=True), index=True)
    # Source timestamp: when the reporter (adapter/user) says this happened.
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    # Ingestion timestamp: when this row actually landed in Postgres.
    ingested_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


#: The same guard the migration installs, for schemas made from this metadata.
APPEND_ONLY = """
CREATE OR REPLACE FUNCTION events_append_only() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'DELETE'
       AND OLD.operation_id::text = current_setting('rhyftwalker.erase_history', true) THEN
        RETURN OLD;
    END IF;
    RAISE EXCEPTION 'events are append-only' USING ERRCODE = 'integrity_constraint_violation';
END $$;
CREATE TRIGGER events_append_only BEFORE UPDATE OR DELETE ON events
FOR EACH ROW EXECUTE FUNCTION events_append_only();
"""
event.listen(Event.__table__, "after_create", DDL(APPEND_ONLY.replace("%", "%%")))  # type: ignore[no-untyped-call]
