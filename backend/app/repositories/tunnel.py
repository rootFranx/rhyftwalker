from app.models.tunnel import Tunnel
from app.repositories.base import CRUDRepository


class TunnelRepository(CRUDRepository[Tunnel]):
    model = Tunnel
