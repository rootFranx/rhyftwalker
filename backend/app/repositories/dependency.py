import uuid

from sqlalchemy import select

from app.models.dependency import Dependency
from app.models.tunnel import Tunnel
from app.repositories.base import CRUDRepository


class DependencyRepository(CRUDRepository[Dependency]):
    model = Dependency

    def list_for_operation(self, operation_id: uuid.UUID) -> list[Dependency]:
        """Dependencies carry no operation_id of their own; scope comes from the tunnel."""
        stmt = (
            select(Dependency)
            .join(Tunnel, Dependency.dependent_tunnel_id == Tunnel.id)
            .where(Tunnel.operation_id == operation_id)
        )
        return list(self.session.execute(stmt).scalars().all())
