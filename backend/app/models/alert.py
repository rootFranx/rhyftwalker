"""Alert: one thing that needs the operator, for as long as it does and after.

There is one row for each kind of trouble with each record, however often it
comes back. A row that never raised anything only remembers how things were
while they were well, so that a later loss can be told from never having had it.
"""
import enum
import uuid
from datetime import datetime
from typing import Any, Optional

from sqlalchemy import DateTime, ForeignKey, Integer, JSON, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin


class AlertKind(str, enum.Enum):
    TUNNEL_LOST = "tunnel_lost"
    #: A tool stopped answering. Says nothing about whether its tunnels are up.
    TOOL_SILENT = "tool_silent"
    CONFLICT = "conflict"
    STALE = "stale"
    #: No route to a host the operator marked as important.
    HOST_UNREACHABLE = "host_unreachable"


class AlertStatus(str, enum.Enum):
    #: Nothing is wrong and nothing ever was. Never shown.
    WATCHING = "watching"
    ACTIVE = "active"
    #: Seen to be well again.
    RECOVERED = "recovered"
    #: What it was about is no longer recorded or watched. Not the same as well.
    CLOSED = "closed"


class Alert(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "alerts"
    __table_args__ = (
        UniqueConstraint("operation_id", "kind", "subject_type", "subject_id", name="uq_alerts_subject"),
    )

    operation_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("operations.id", ondelete="CASCADE"), nullable=False
    )
    # Plain text, like the entity types of events: adding a kind needs no migration.
    kind: Mapped[str] = mapped_column(String(32), nullable=False)
    #: "tunnel", "host", "integration" and so on. The record may be gone by now.
    subject_type: Mapped[str] = mapped_column(String(32), nullable=False)
    subject_id: Mapped[uuid.UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    summary: Mapped[str] = mapped_column(Text, nullable=False)
    detail: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, server_default="{}", nullable=False)
    #: How often it was raised.
    occurrences: Mapped[int] = mapped_column(Integer, default=0, server_default="0", nullable=False)
    first_raised_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    #: When the latest occurrence began.
    raised_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    ended_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    #: For the latest occurrence only: a new one has not been seen by anyone.
    acknowledged_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    acknowledged_by: Mapped[Optional[str]] = mapped_column(String(120))
