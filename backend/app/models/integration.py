"""A configured connection to a running tunnelling tool."""
import enum
import uuid
from datetime import datetime
from typing import Any, Optional

from sqlalchemy import Boolean, DateTime, Enum as SAEnum, ForeignKey, Integer, JSON, String, Text
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin, enum_values_callable


class IntegrationKind(str, enum.Enum):
    LIGOLO = "ligolo"
    CHISEL = "chisel"


class IntegrationStatus(str, enum.Enum):
    PENDING = "pending"
    ONLINE = "online"
    #: The last check failed, but recently enough that its last answer still stands.
    FAILING = "failing"
    #: Failed repeatedly: its tunnels have been set to unknown.
    OFFLINE = "offline"
    DISABLED = "disabled"


class Integration(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "integrations"

    operation_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("operations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    kind: Mapped[IntegrationKind] = mapped_column(
        SAEnum(IntegrationKind, name="integration_kind", values_callable=enum_values_callable),
        nullable=False,
    )
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    #: The recorded host the proxy or server runs on.
    host_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("hosts.id", ondelete="CASCADE"), nullable=False, index=True
    )
    #: Connection settings. Names a secret file; never contains the secret.
    config: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    interval_seconds: Mapped[int] = mapped_column(Integer, default=15, nullable=False)
    status: Mapped[IntegrationStatus] = mapped_column(
        SAEnum(IntegrationStatus, name="integration_status", values_callable=enum_values_callable),
        default=IntegrationStatus.PENDING,
        nullable=False,
    )
    tool_version: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    consecutive_failures: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    last_attempt_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    last_success_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    last_error: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    warnings: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
