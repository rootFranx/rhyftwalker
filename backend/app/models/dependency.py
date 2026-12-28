"""Dependency: declares that one tunnel depends on another."""
import enum
import uuid
from typing import TYPE_CHECKING

from sqlalchemy import Enum as SAEnum, ForeignKey
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin, enum_values_callable

if TYPE_CHECKING:
    from app.models.tunnel import Tunnel


class DependencyType(str, enum.Enum):
    ROUTING = "routing"
    PROCESS = "process"
    HOST_AVAILABILITY = "host_availability"


class Dependency(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "dependencies"

    dependent_tunnel_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("tunnels.id", ondelete="CASCADE"), nullable=False, index=True
    )
    depends_on_tunnel_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("tunnels.id", ondelete="CASCADE"), nullable=False, index=True
    )
    dependency_type: Mapped[DependencyType] = mapped_column(
        SAEnum(DependencyType, name="dependency_type", values_callable=enum_values_callable),
        nullable=False,
    )

    dependent_tunnel: Mapped["Tunnel"] = relationship(
        back_populates="dependent_links", foreign_keys=[dependent_tunnel_id]
    )
    depends_on_tunnel: Mapped["Tunnel"] = relationship(
        back_populates="depended_on_by_links", foreign_keys=[depends_on_tunnel_id]
    )
