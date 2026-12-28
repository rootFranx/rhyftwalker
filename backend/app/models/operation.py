"""Operation: the top-level container every other entity belongs to."""
import enum
from typing import TYPE_CHECKING, Any

from sqlalchemy import Enum as SAEnum, JSON, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin, enum_values_callable

if TYPE_CHECKING:
    from app.models.host import Host
    from app.models.network import Network
    from app.models.tunnel import Tunnel


class OperationStatus(str, enum.Enum):
    ACTIVE = "active"
    ARCHIVED = "archived"


class Operation(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "operations"

    name: Mapped[str] = mapped_column(String(255), nullable=False)
    status: Mapped[OperationStatus] = mapped_column(
        SAEnum(OperationStatus, name="operation_status", values_callable=enum_values_callable),
        default=OperationStatus.ACTIVE,
        nullable=False,
    )
    # A free-form note kept for existing records. Nothing enforces it: what may
    # be scanned is decided by DiscoveryScope alone.
    scope_definition: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)

    hosts: Mapped[list["Host"]] = relationship(back_populates="operation", cascade="all, delete-orphan")
    networks: Mapped[list["Network"]] = relationship(back_populates="operation", cascade="all, delete-orphan")
    tunnels: Mapped[list["Tunnel"]] = relationship(back_populates="operation", cascade="all, delete-orphan")
