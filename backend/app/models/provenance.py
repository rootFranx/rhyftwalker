"""Where a record came from, and how far to trust it.

An Observation is what one source last said about one record. Its external
key is the source's own name for the thing, which is what makes a repeated
collection update a record rather than duplicate it.
"""
import enum
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from sqlalchemy import DateTime, Enum as SAEnum, ForeignKey, JSON, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin, enum_values_callable


#: Automated sources that have been silent this long no longer count as current.
STALE_AFTER = timedelta(hours=24)


class ReviewStatus(str, enum.Enum):
    #: Seen by a collector or adapter; nobody has vouched for it yet.
    DISCOVERED = "discovered"
    #: Entered or accepted by an operator.
    CONFIRMED = "confirmed"
    #: Dismissed by an operator. Kept, so the next collection does not bring it back.
    REJECTED = "rejected"


class SourceKind(str, enum.Enum):
    DISCOVERY = "discovery"
    LIGOLO = "ligolo"
    CHISEL = "chisel"


class EntityType(str, enum.Enum):
    HOST = "host"
    NETWORK = "network"
    INTERFACE = "interface"
    TUNNEL = "tunnel"
    ROUTE = "route"


class ProvenanceMixin:
    """Trust and freshness columns shared by everything a source can report."""

    evidence_source: Mapped[str] = mapped_column(
        String(100), nullable=False, default="manual", server_default="manual"
    )
    review_status: Mapped[ReviewStatus] = mapped_column(
        SAEnum(ReviewStatus, name="review_status", values_callable=enum_values_callable),
        default=ReviewStatus.CONFIRMED,
        server_default="confirmed",
        nullable=False,
    )
    #: Names of the fields an operator set. A source never overwrites these.
    confirmed_fields: Mapped[list[str]] = mapped_column(
        JSON, default=list, server_default="[]", nullable=False
    )
    #: When any automated source last saw it. Null for purely manual records.
    last_observed_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    #: Set once every source that used to see it has stopped seeing it.
    stale_since: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    @property
    def is_stale(self) -> bool:
        if self.stale_since is not None:
            return True
        if self.last_observed_at is None:
            return False
        return datetime.now(timezone.utc) - self.last_observed_at > STALE_AFTER


class Observation(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "observations"
    __table_args__ = (
        UniqueConstraint(
            "operation_id",
            "source_kind",
            "source_ref",
            "entity_type",
            "external_key",
            name="uq_observations_identity",
        ),
    )

    operation_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("operations.id", ondelete="CASCADE"), nullable=False
    )
    entity_type: Mapped[EntityType] = mapped_column(
        SAEnum(EntityType, name="observed_entity", values_callable=enum_values_callable),
        nullable=False,
    )
    # Not a foreign key: it points at one of five tables. Merging moves it.
    entity_id: Mapped[uuid.UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False, index=True)
    source_kind: Mapped[SourceKind] = mapped_column(
        SAEnum(SourceKind, name="source_kind", values_callable=enum_values_callable), nullable=False
    )
    #: Which collector or integration: an integration id, "scope:<id>", "local:<machine>".
    source_ref: Mapped[str] = mapped_column(String(200), nullable=False)
    source_name: Mapped[str] = mapped_column(String(200), nullable=False)
    external_key: Mapped[str] = mapped_column(Text, nullable=False)
    #: What the source last reported, normalised.
    data: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    #: Reported values that differ from what is recorded and were not applied.
    conflicts: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    first_observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    last_observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    #: When this source looked again and it was gone, or the source itself was lost.
    missing_since: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
