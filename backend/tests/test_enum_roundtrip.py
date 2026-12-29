"""Every enum column must store and read back its *value* ("active"), not its
member *name* ("ACTIVE"). SQLAlchemy sends the name unless values_callable is
set, and the enum types in PostgreSQL have the lowercase values as labels.

One row is made in every table that has an enum column, and read back with a
fresh query: the object in memory would look right even if the database held
the wrong string.
"""
from datetime import datetime, timezone

from sqlalchemy import select

from app.models.dependency import Dependency, DependencyType
from app.models.event import Event, EventSource
from app.models.host import Host, HostRole
from app.models.operation import Operation, OperationStatus
from app.models.route import Route, VerificationStatus
from app.models.tunnel import Tunnel, TunnelState, TunnelTechnology, TunnelType


def test_operation_status_roundtrips_as_value(db_session) -> None:
    op = Operation(name="Enum Roundtrip Op")
    db_session.add(op)
    db_session.flush()
    db_session.expire_all()  # force a real read from Postgres, not the cached Python object

    fetched = db_session.execute(select(Operation).where(Operation.id == op.id)).scalar_one()
    assert fetched.status == OperationStatus.ACTIVE
    assert fetched.status.value == "active"


def test_host_role_roundtrips_as_value(db_session) -> None:
    op = Operation(name="Enum Roundtrip Op")
    db_session.add(op)
    db_session.flush()

    host = Host(operation_id=op.id, hostname="roundtrip-host", primary_role=HostRole.PIVOT)
    db_session.add(host)
    db_session.flush()
    db_session.expire_all()

    fetched = db_session.execute(select(Host).where(Host.id == host.id)).scalar_one()
    assert fetched.primary_role == HostRole.PIVOT
    assert fetched.primary_role.value == "pivot"


def test_tunnel_enums_roundtrip_as_values(db_session) -> None:
    op = Operation(name="Enum Roundtrip Op")
    db_session.add(op)
    db_session.flush()
    source = Host(operation_id=op.id, hostname="source", primary_role=HostRole.OPERATOR)
    target = Host(operation_id=op.id, hostname="target", primary_role=HostRole.PIVOT)
    db_session.add_all([source, target])
    db_session.flush()

    tunnel = Tunnel(
        operation_id=op.id,
        tunnel_type=TunnelType.SOCKS,
        technology=TunnelTechnology.MANUAL,
        source_host_id=source.id,
        target_host_id=target.id,
        state=TunnelState.CONNECTED,
    )
    db_session.add(tunnel)
    db_session.flush()
    db_session.expire_all()

    fetched = db_session.execute(select(Tunnel).where(Tunnel.id == tunnel.id)).scalar_one()
    assert fetched.tunnel_type == TunnelType.SOCKS and fetched.tunnel_type.value == "socks"
    assert fetched.technology == TunnelTechnology.MANUAL and fetched.technology.value == "manual"
    assert fetched.state == TunnelState.CONNECTED and fetched.state.value == "connected"


def test_dependency_type_roundtrips_as_value(db_session) -> None:
    op = Operation(name="Enum Roundtrip Op")
    db_session.add(op)
    db_session.flush()
    source = Host(operation_id=op.id, hostname="source", primary_role=HostRole.OPERATOR)
    target = Host(operation_id=op.id, hostname="target", primary_role=HostRole.PIVOT)
    db_session.add_all([source, target])
    db_session.flush()
    tunnel_a = Tunnel(
        operation_id=op.id, tunnel_type=TunnelType.SOCKS, technology=TunnelTechnology.MANUAL,
        source_host_id=source.id, target_host_id=target.id,
    )
    tunnel_b = Tunnel(
        operation_id=op.id, tunnel_type=TunnelType.SOCKS, technology=TunnelTechnology.MANUAL,
        source_host_id=target.id, target_host_id=source.id,
    )
    db_session.add_all([tunnel_a, tunnel_b])
    db_session.flush()

    dependency = Dependency(
        dependent_tunnel_id=tunnel_a.id,
        depends_on_tunnel_id=tunnel_b.id,
        dependency_type=DependencyType.ROUTING,
    )
    db_session.add(dependency)
    db_session.flush()
    db_session.expire_all()

    fetched = db_session.execute(select(Dependency).where(Dependency.id == dependency.id)).scalar_one()
    assert fetched.dependency_type == DependencyType.ROUTING
    assert fetched.dependency_type.value == "routing"


def test_route_verification_status_roundtrips_as_value(db_session) -> None:
    op = Operation(name="Enum Roundtrip Op")
    db_session.add(op)
    db_session.flush()
    source = Host(operation_id=op.id, hostname="source", primary_role=HostRole.OPERATOR)
    target = Host(operation_id=op.id, hostname="target", primary_role=HostRole.PIVOT)
    db_session.add_all([source, target])
    db_session.flush()

    route = Route(
        operation_id=op.id,
        source_host_id=source.id,
        destination_host_id=target.id,
        verification_status=VerificationStatus.DECLARED,
    )
    db_session.add(route)
    db_session.flush()
    db_session.expire_all()

    fetched = db_session.execute(select(Route).where(Route.id == route.id)).scalar_one()
    assert fetched.verification_status == VerificationStatus.DECLARED
    assert fetched.verification_status.value == "declared"


def test_event_source_roundtrips_as_value(db_session) -> None:
    op = Operation(name="Enum Roundtrip Op")
    db_session.add(op)
    db_session.flush()

    event = Event(
        operation_id=op.id,
        event_type="roundtrip_probe",
        payload={},
        source=EventSource.SYSTEM,
        occurred_at=datetime.now(timezone.utc),
    )
    db_session.add(event)
    db_session.flush()
    db_session.expire_all()

    fetched = db_session.execute(select(Event).where(Event.id == event.id)).scalar_one()
    assert fetched.source == EventSource.SYSTEM
    assert fetched.source.value == "system"
