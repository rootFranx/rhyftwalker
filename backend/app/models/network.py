"""Network: a subnet known within an operation."""
import uuid
from typing import Optional, TYPE_CHECKING

from sqlalchemy import Boolean, ForeignKey, String
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin
from app.models.provenance import ProvenanceMixin

if TYPE_CHECKING:
    from app.models.host import NetworkInterface
    from app.models.operation import Operation


class Network(UUIDPrimaryKeyMixin, TimestampMixin, ProvenanceMixin, Base):
    __tablename__ = "networks"

    operation_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("operations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    cidr: Mapped[str] = mapped_column(String(64), nullable=False)
    label: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    # Marks the network on the map. DiscoveryScope decides what may be scanned.
    is_target_scope: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    operation: Mapped["Operation"] = relationship(back_populates="networks")
    interfaces: Mapped[list["NetworkInterface"]] = relationship(back_populates="network")
