"""Tunnel: the central entity in the pivot graph.

Listener attributes (port, protocol) live directly on Tunnel rather than
a separate Listener table for Phase 2 -- an explicit simplification from
Section 16 of the architecture review, applied here since the MVP scope
you approved prioritizes "avoid feature creep." Promote them to their
own table later if a case appears for a listener with no associated
tunnel; nothing here blocks that split.
"""
import enum
import uuid
from datetime import datetime
from typing import Optional, TYPE_CHECKING

from sqlalchemy import DateTime, Enum as SAEnum, ForeignKey, Integer, String
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin, enum_values_callable
from app.models.provenance import ProvenanceMixin

if TYPE_CHECKING:
    from app.models.dependency import Dependency
    from app.models.host import Host
    from app.models.operation import Operation


class TunnelType(str, enum.Enum):
    SOCKS = "socks"
    PORT_FORWARD = "port_forward"
    REVERSE_TUNNEL = "reverse_tunnel"
    OTHER = "other"


class TunnelTechnology(str, enum.Enum):
    LIGOLO = "ligolo"
    CHISEL = "chisel"
    MANUAL = "manual"
    SIMULATED = "simulated"


class TunnelState(str, enum.Enum):
    CONNECTED = "connected"
    REACHABLE = "reachable"
    UNKNOWN = "unknown"
    DISCONNECTED = "disconnected"


class Tunnel(UUIDPrimaryKeyMixin, TimestampMixin, ProvenanceMixin, Base):
    __tablename__ = "tunnels"

    operation_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("operations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    tunnel_type: Mapped[TunnelType] = mapped_column(
        SAEnum(TunnelType, name="tunnel_type", values_callable=enum_values_callable), nullable=False
    )
    technology: Mapped[TunnelTechnology] = mapped_column(
        SAEnum(TunnelTechnology, name="tunnel_technology", values_callable=enum_values_callable),
        nullable=False,
    )
    source_host_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("hosts.id", ondelete="CASCADE"), nullable=False, index=True
    )
    target_host_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("hosts.id", ondelete="SET NULL"), nullable=True, index=True
    )
    state: Mapped[TunnelState] = mapped_column(
        SAEnum(TunnelState, name="tunnel_state", values_callable=enum_values_callable),
        default=TunnelState.UNKNOWN,
        nullable=False,
    )
    # The occurred_at of the last report actually applied to `state` --
    # the basis for the deterministic staleness check in
    # app.services.tunnel_state_service (Section 17, decision 3).
    state_updated_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    # When a tool that manages this tunnel last confirmed its state directly.
    # A person's report never sets this.
    last_verified_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    listener_port: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    listener_protocol: Mapped[Optional[str]] = mapped_column(String(16), nullable=True)
    #: Where it accepts connections: 127.0.0.1 for its own machine only.
    listener_address: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    #: For a single forwarded port, where it comes out as seen from the target
    #: host, such as 10.5.0.20:443. Empty means nobody has said.
    forwards_to: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)

    operation: Mapped["Operation"] = relationship(back_populates="tunnels")
    source_host: Mapped["Host"] = relationship(foreign_keys=[source_host_id])
    target_host: Mapped[Optional["Host"]] = relationship(foreign_keys=[target_host_id])
    dependent_links: Mapped[list["Dependency"]] = relationship(
        back_populates="dependent_tunnel",
        foreign_keys="Dependency.dependent_tunnel_id",
        cascade="all, delete-orphan",
    )
    depended_on_by_links: Mapped[list["Dependency"]] = relationship(
        back_populates="depends_on_tunnel",
        foreign_keys="Dependency.depends_on_tunnel_id",
        cascade="all, delete-orphan",
    )
