from app.models.host import Host
from app.repositories.base import CRUDRepository


class HostRepository(CRUDRepository[Host]):
    model = Host
