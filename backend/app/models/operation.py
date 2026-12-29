"""Operation: the top-level container every other entity belongs to."""
import enum
from datetime import date
from typing import TYPE_CHECKING, Any, Optional

from sqlalchemy import Date, Enum as SAEnum, JSON, String, Text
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
    # A free-form note kept for existing records. Nothing reads it: the scope of
    # the engagement is in included_ranges and excluded_ranges.
    scope_definition: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)

    client: Mapped[Optional[str]] = mapped_column(String(255))
    #: The contract or ticket the work is done under.
    reference: Mapped[Optional[str]] = mapped_column(String(255))
    description: Mapped[Optional[str]] = mapped_column(Text)
    #: Both days are part of the engagement.
    starts_on: Mapped[Optional[date]] = mapped_column(Date)
    ends_on: Mapped[Optional[date]] = mapped_column(Date)
    rules_of_engagement: Mapped[Optional[str]] = mapped_column(Text)
    notes: Mapped[Optional[str]] = mapped_column(Text)
    #: What may be scanned at all. Empty when nobody said, which limits nothing.
    included_ranges: Mapped[list[str]] = mapped_column(JSON, default=list, server_default="[]", nullable=False)
    #: What is never contacted. See app.discovery.engagement.
    excluded_ranges: Mapped[list[str]] = mapped_column(JSON, default=list, server_default="[]", nullable=False)

    hosts: Mapped[list["Host"]] = relationship(back_populates="operation", cascade="all, delete-orphan")
    networks: Mapped[list["Network"]] = relationship(back_populates="operation", cascade="all, delete-orphan")
    tunnels: Mapped[list["Tunnel"]] = relationship(back_populates="operation", cascade="all, delete-orphan")
