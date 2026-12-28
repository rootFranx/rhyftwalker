"""Shared declarative base and mixins for all ORM models."""
import enum
import uuid
from datetime import datetime

from sqlalchemy import DateTime, func
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    """Base class for every RHYFTWALKER ORM model."""


class UUIDPrimaryKeyMixin:
    id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


def enum_values_callable(enum_cls: type[enum.Enum]) -> list[str]:
    """Use each Python Enum member's *value* (e.g. "active"), not its
    *name* (e.g. "ACTIVE"), as the set of labels SQLAlchemy sends to
    Postgres for a ``sqlalchemy.Enum`` column.

    Every enum in this codebase is ``class X(str, enum.Enum)`` with
    lowercase values, and every Postgres enum type the migration creates
    uses those lowercase values as its labels. Without this callable,
    SQLAlchemy's default behaviour sends the member *name* on insert,
    which does not exist as a label in the database type and fails with
    "invalid input value for enum ...". Pass this to every
    ``SAEnum(...)`` call in this package -- see Stage 3.0 of Phase 3 for
    where this was found and fixed across all 8 enum columns.
    """
    return [member.value for member in enum_cls]
