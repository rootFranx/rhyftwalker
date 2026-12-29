"""Route and RouteStep: a stored path through tunnels. Not used yet.

app.routing works routes out on demand, and nothing writes to these tables.
"""
import enum
import uuid
from typing import Optional, TYPE_CHECKING

from sqlalchemy import Enum as SAEnum, Float, ForeignKey, Integer
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin, enum_values_callable

if TYPE_CHECKING:
    from app.models.tunnel import Tunnel


class VerificationStatus(str, enum.Enum):
    THEORETICAL = "theoretical"
    DECLARED = "declared"
    VERIFIED = "verified"


class Route(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "routes"

    operation_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("operations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    source_host_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("hosts.id", ondelete="CASCADE"), nullable=False
    )
    destination_host_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("hosts.id", ondelete="CASCADE"), nullable=False
    )
    verification_status: Mapped[VerificationStatus] = mapped_column(
        SAEnum(
            VerificationStatus,
            name="route_verification_status",
            values_callable=enum_values_callable,
        ),
        default=VerificationStatus.THEORETICAL,
        nullable=False,
    )
    cost: Mapped[Optional[float]] = mapped_column(Float, nullable=True)

    steps: Mapped[list["RouteStep"]] = relationship(
        back_populates="route", order_by="RouteStep.sequence", cascade="all, delete-orphan"
    )


class RouteStep(UUIDPrimaryKeyMixin, Base):
    """One hop of a Routes path, in order."""

    __tablename__ = "route_steps"

    route_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("routes.id", ondelete="CASCADE"), nullable=False, index=True
    )
    tunnel_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("tunnels.id", ondelete="CASCADE"), nullable=False
    )
    sequence: Mapped[int] = mapped_column(Integer, nullable=False)

    route: Mapped["Route"] = relationship(back_populates="steps")
    tunnel: Mapped["Tunnel"] = relationship()
