"""SQLAlchemy ORM models.

Imports every model module so Base.metadata is fully populated wherever
`from app.models import Base` is used (critically, in alembic/env.py).
"""
from app.models.base import Base
from app.models.dependency import Dependency, DependencyType
from app.models.event import Event, EventSource
from app.models.host import Host, HostRole, NetworkInterface
from app.models.network import Network
from app.models.operation import Operation, OperationStatus
from app.models.route import Route, RouteStep, VerificationStatus
from app.models.tunnel import Tunnel, TunnelState, TunnelTechnology, TunnelType

__all__ = [
    "Base",
    "Operation",
    "OperationStatus",
    "Host",
    "HostRole",
    "NetworkInterface",
    "Network",
    "Tunnel",
    "TunnelState",
    "TunnelTechnology",
    "TunnelType",
    "Dependency",
    "DependencyType",
    "Route",
    "RouteStep",
    "VerificationStatus",
    "Event",
    "EventSource",
]
