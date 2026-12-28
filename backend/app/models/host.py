"""Host and NetworkInterface entities."""
import enum
import uuid
from typing import Optional

from sqlalchemy import Enum as SAEnum, ForeignKey, String
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin, enum_values_callable


class HostRole(str, enum.Enum):
    OPERATOR = "operator"
    PIVOT = "pivot"
    TARGET = "target"
    UNKNOWN = "unknown"


class Host(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "hosts"

    operation_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("operations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    hostname: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    primary_role: Mapped[HostRole] = mapped_column(
        SAEnum(HostRole, name="host_role", values_callable=enum_values_callable),
        default=HostRole.UNKNOWN,
        nullable=False,
    )
    # Which adapter (or "manual") reported this host -- Section 6 of the
    # architecture review. Not a foreign key: adapters are code, not data.
    evidence_source: Mapped[str] = mapped_column(String(100), nullable=False, default="manual")

    operation: Mapped["Operation"] = relationship(back_populates="hosts")
    interfaces: Mapped[list["NetworkInterface"]] = relationship(
        back_populates="host", cascade="all, delete-orphan"
    )


class NetworkInterface(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "network_interfaces"

    host_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("hosts.id", ondelete="CASCADE"), nullable=False, index=True
    )
    network_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("networks.id", ondelete="SET NULL"), nullable=True, index=True
    )
    ip_address: Mapped[str] = mapped_column(String(64), nullable=False)
    interface_name: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)

    host: Mapped["Host"] = relationship(back_populates="interfaces")
    network: Mapped[Optional["Network"]] = relationship(back_populates="interfaces")
