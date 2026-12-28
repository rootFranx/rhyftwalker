"""Generic CRUD repository, parameterized by model type.

Factors out the mechanical get/list/create/delete pattern used by every
operation-scoped entity repository below. Deliberately does not grow
query-building features beyond simple equality filters -- anything more
specific (the route-analysis query, the stale-aware tunnel state update)
belongs in its own service/repository, not bolted onto this base class.
"""
import uuid
from typing import Generic, TypeVar

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.base import Base

ModelT = TypeVar("ModelT", bound=Base)


class CRUDRepository(Generic[ModelT]):
    model: type[ModelT]

    def __init__(self, session: Session) -> None:
        self.session = session

    def get(self, id_: uuid.UUID) -> ModelT | None:
        return self.session.get(self.model, id_)

    def list(self, **filters: object) -> list[ModelT]:
        stmt = select(self.model)
        for key, value in filters.items():
            stmt = stmt.where(getattr(self.model, key) == value)
        return list(self.session.execute(stmt).scalars().all())

    def create(self, **fields: object) -> ModelT:
        obj = self.model(**fields)
        self.session.add(obj)
        self.session.flush()
        return obj

    def delete(self, obj: ModelT) -> None:
        self.session.delete(obj)
