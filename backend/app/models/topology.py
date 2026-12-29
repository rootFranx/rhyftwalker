"""TopologyLayout: how the operator arranged the picture of an operation.

It says nothing about the infrastructure, so it is no part of the record: it is
not logged, and an archived operation can still be looked at from another side.
"""
import uuid
from typing import Any, Optional

from sqlalchemy import ForeignKey, JSON
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin


class TopologyLayout(TimestampMixin, Base):
    __tablename__ = "topology_layouts"

    operation_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("operations.id", ondelete="CASCADE"), primary_key=True
    )
    #: Where things were put by hand: {"host:<id>": {"x": 1.0, "z": 2.0}}.
    pins: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, server_default="{}", nullable=False)
    #: Networks drawn as one object. Null until the operator chose any.
    folded: Mapped[Optional[list[str]]] = mapped_column(JSON(none_as_null=True))
    camera: Mapped[Optional[dict[str, Any]]] = mapped_column(JSON(none_as_null=True))
