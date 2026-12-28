import uuid

from sqlalchemy import select

from app.models.host import Host, NetworkInterface
from app.models.network import Network
from app.repositories.base import CRUDRepository


class NetworkRepository(CRUDRepository[Network]):
    model = Network


class NetworkInterfaceRepository(CRUDRepository[NetworkInterface]):
    model = NetworkInterface

    def list_for_operation(self, operation_id: uuid.UUID) -> list[NetworkInterface]:
        """Interfaces carry no operation_id of their own; scope comes from the host."""
        stmt = (
            select(NetworkInterface)
            .join(Host, NetworkInterface.host_id == Host.id)
            .where(Host.operation_id == operation_id)
        )
        return list(self.session.execute(stmt).scalars().all())
