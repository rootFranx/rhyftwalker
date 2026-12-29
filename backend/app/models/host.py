"""Host and NetworkInterface entities."""
import enum
import uuid
from typing import Optional, TYPE_CHECKING

from sqlalchemy import Boolean, Enum as SAEnum, ForeignKey, String
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin, enum_values_callable
from app.models.provenance import ProvenanceMixin

if TYPE_CHECKING:
    from app.models.network import Network
    from app.models.operation import Operation


class HostRole(str, enum.Enum):
    OPERATOR = "operator"
    PIVOT = "pivot"
    TARGET = "target"
    UNKNOWN = "unknown"


class Host(UUIDPrimaryKeyMixin, TimestampMixin, ProvenanceMixin, Base):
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
    # The best label a source could give when no hostname is known, such as an
    # address. Shown as a name, but never treated as an identified hostname.
    observed_name: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    #: The operator wants to know when no route leads here any more.
    is_important: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false", nullable=False)

    operation: Mapped["Operation"] = relationship(back_populates="hosts")
    interfaces: Mapped[list["NetworkInterface"]] = relationship(
        back_populates="host", cascade="all, delete-orphan"
    )


class NetworkInterface(UUIDPrimaryKeyMixin, TimestampMixin, ProvenanceMixin, Base):
    __tablename__ = "network_interfaces"

    host_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("hosts.id", ondelete="CASCADE"), nullable=False, index=True
    )
    network_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("networks.id", ondelete="SET NULL"), nullable=True, index=True
    )
    ip_address: Mapped[str] = mapped_column(String(64), nullable=False)
    interface_name: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    mac_address: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)

    host: Mapped["Host"] = relationship(back_populates="interfaces")
    network: Mapped[Optional["Network"]] = relationship(back_populates="interfaces")
