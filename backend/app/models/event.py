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
from typing import Any

from sqlalchemy import BigInteger, DateTime, Enum as SAEnum, ForeignKey, JSON, String, func
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, enum_values_callable


class EventSource(str, enum.Enum):
    ADAPTER = "adapter"
    USER = "user"
    SYSTEM = "system"


class Event(Base):
    __tablename__ = "events"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    operation_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("operations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    event_type: Mapped[str] = mapped_column(String(100), nullable=False)
    payload: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    source: Mapped[EventSource] = mapped_column(
        SAEnum(EventSource, name="event_source", values_callable=enum_values_callable), nullable=False
    )
    # Source timestamp: when the reporter (adapter/user) says this happened.
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    # Ingestion timestamp: when this row actually landed in Postgres.
    ingested_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    operation: Mapped["Operation"] = relationship(back_populates="events")
