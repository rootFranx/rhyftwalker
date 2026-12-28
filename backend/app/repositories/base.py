"""Generic CRUD repository, parameterized by model type.

Factors out the mechanical get/list/create/delete pattern used by every
operation-scoped entity repository below. Deliberately does not grow
query-building features beyond simple equality filters -- anything more
specific (the route-analysis query, the stale-aware tunnel state update)
belongs in its own service/repository, not bolted onto this base class.
"""
import uuid
from typing import Any, Generic, TypeVar

from sqlalchemy import Select, select
from sqlalchemy.orm import Session

from app.models.base import Base

ModelT = TypeVar("ModelT", bound=Base)


class CRUDRepository(Generic[ModelT]):
    model: type[ModelT]

    def __init__(self, session: Session) -> None:
        self.session = session

    def get(self, id_: uuid.UUID) -> ModelT | None:
        return self.session.get(self.model, id_)

    def _oldest_first(self, stmt: Select[ModelT]) -> list[ModelT]:
        """Without an ORDER BY, PostgreSQL may move a row in the results whenever it is updated."""
        # Defined above list(), which hides the builtin from annotations after it.
        model: Any = self.model
        stmt = stmt.order_by(model.created_at, model.id)
        return list(self.session.execute(stmt).scalars().all())

    def list(self, **filters: object) -> list[ModelT]:
        stmt = select(self.model)
        for key, value in filters.items():
            stmt = stmt.where(getattr(self.model, key) == value)
        return self._oldest_first(stmt)

    def create(self, **fields: object) -> ModelT:
        obj = self.model(**fields)
        self.session.add(obj)
        self.session.flush()
        return obj

    def delete(self, obj: ModelT) -> None:
        self.session.delete(obj)
