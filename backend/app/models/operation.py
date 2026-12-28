"""Operation: the top-level container every other entity belongs to."""
import enum

from sqlalchemy import Enum as SAEnum, JSON, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin, enum_values_callable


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
    # Authorized target networks/hosts (Section 10 of the Phase 0
    # architecture review). Not enforced by anything yet -- ConnectivityProbe
    # and its scope check are a Phase 6 deliverable -- the field exists now
    # so a later phase does not need a migration just to add it.
    scope_definition: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)

    hosts: Mapped[list["Host"]] = relationship(back_populates="operation", cascade="all, delete-orphan")
    networks: Mapped[list["Network"]] = relationship(back_populates="operation", cascade="all, delete-orphan")
    tunnels: Mapped[list["Tunnel"]] = relationship(back_populates="operation", cascade="all, delete-orphan")
    events: Mapped[list["Event"]] = relationship(back_populates="operation", cascade="all, delete-orphan")
