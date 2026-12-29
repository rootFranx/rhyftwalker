"""A line of a host's routing table: it can send traffic for `destination`."""
import uuid
from typing import Optional

from sqlalchemy import BigInteger, ForeignKey, String
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin
from app.models.provenance import ProvenanceMixin


class RoutingEntry(UUIDPrimaryKeyMixin, TimestampMixin, ProvenanceMixin, Base):
    __tablename__ = "routing_entries"

    host_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("hosts.id", ondelete="CASCADE"), nullable=False, index=True
    )
    destination: Mapped[str] = mapped_column(String(64), nullable=False)
    gateway: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    interface_name: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    # Windows and Linux both allow metrics beyond a signed 32-bit integer.
    metric: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True)
    #: The recorded network this leads to, when that is known.
    network_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("networks.id", ondelete="SET NULL"), index=True
    )
    #: The tunnel that carries it, for routes a pivoting tool installed.
    tunnel_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("tunnels.id", ondelete="SET NULL"), index=True
    )
    #: "tcp" or "udp" when nothing else gets through this way. Only an operator says so.
    protocol: Mapped[Optional[str]] = mapped_column(String(8), nullable=True)
