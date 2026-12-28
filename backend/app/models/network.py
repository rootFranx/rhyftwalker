"""Network: a subnet known within an operation."""
import uuid
from typing import Optional

from sqlalchemy import Boolean, ForeignKey, String
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin
from app.models.provenance import ProvenanceMixin


class Network(UUIDPrimaryKeyMixin, TimestampMixin, ProvenanceMixin, Base):
    __tablename__ = "networks"

    operation_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("operations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    cidr: Mapped[str] = mapped_column(String(64), nullable=False)
    label: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    # Ties into Operation.scope_definition / scope enforcement (Section 10)
    # once ConnectivityProbe exists in Phase 6.
    is_target_scope: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    operation: Mapped["Operation"] = relationship(back_populates="networks")
    interfaces: Mapped[list["NetworkInterface"]] = relationship(back_populates="network")
