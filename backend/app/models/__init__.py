"""SQLAlchemy ORM models.

Imports every model module so Base.metadata is fully populated wherever
`from app.models import Base` is used (critically, in alembic/env.py).
"""
from app.models.access import AccessGrant, GrantKind
from app.models.alert import Alert, AlertKind, AlertStatus
from app.models.base import Base
from app.models.dependency import Dependency, DependencyType
from app.models.discovery import DiscoveryJob, DiscoveryScope, JobKind, JobStatus
from app.models.event import Event, EventSource
from app.models.host import Host, HostRole, NetworkInterface
from app.models.integration import Integration, IntegrationKind, IntegrationStatus
from app.models.network import Network
from app.models.note import Note
from app.models.operation import Operation, OperationStatus
from app.models.provenance import EntityType, Observation, ReviewStatus, SourceKind
from app.models.route import Route, RouteStep, VerificationStatus
from app.models.routing import RoutingEntry
from app.models.topology import TopologyLayout
from app.models.tunnel import Tunnel, TunnelState, TunnelTechnology, TunnelType

__all__ = [
    "AccessGrant",
    "Alert",
    "AlertKind",
    "AlertStatus",
    "Base",
    "GrantKind",
    "Operation",
    "OperationStatus",
    "Host",
    "HostRole",
    "NetworkInterface",
    "Network",
    "Note",
    "TopologyLayout",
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
    "DiscoveryJob",
    "DiscoveryScope",
    "JobKind",
    "JobStatus",
    "Integration",
    "IntegrationKind",
    "IntegrationStatus",
    "EntityType",
    "Observation",
    "ReviewStatus",
    "SourceKind",
    "RoutingEntry",
]
