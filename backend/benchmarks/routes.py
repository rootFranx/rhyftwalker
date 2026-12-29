"""How long route questions take on a large operation.

Fills the test database with one operation, asks each question through the API
and prints the times. Needs RHYFTWALKER_TEST_DATABASE_URL and, like the tests,
refuses any other database:

    docker compose -f infrastructure/docker/docker-compose.test.yml run --rm tests \\
        python -m benchmarks.routes

The operation has `size` hosts. One in 25 is a pivot, each on a segment of its
own, and one segment in four reuses a range used elsewhere. Half the pivots hang
off the operator and half off another pivot. Tunnels are Ligolo-ng, SOCKS and
single port forwards in turn, and one in ten is down.

With `dense` after the size, one host in four is a pivot, every segment has the
same range, every pivot has a default route, and three tunnels lead to each.
"""
import random
import statistics
import sys
import time
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, insert, text
from sqlalchemy.orm import Session, sessionmaker

from app.core.access import issue
from app.core.config import get_settings
from app.core.db import get_db
from app.main import create_app
from app.models import (
    Base,
    GrantKind,
    Host,
    HostRole,
    Network,
    NetworkInterface,
    Operation,
    RoutingEntry,
    Tunnel,
    TunnelState,
    TunnelTechnology,
    TunnelType,
)
from tests.db_safety import DatabaseTestSettings, require_safe_test_database_url

RUNS = 7
KINDS = (
    (TunnelType.OTHER, TunnelTechnology.LIGOLO),
    (TunnelType.SOCKS, TunnelTechnology.CHISEL),
    (TunnelType.PORT_FORWARD, TunnelTechnology.CHISEL),
)


def fill(session: Session, size: int, dense: bool) -> tuple[uuid.UUID, uuid.UUID, list[uuid.UUID], list[uuid.UUID]]:
    chance = random.Random(7)
    now = datetime.now(timezone.utc)
    new = lambda: uuid.UUID(int=chance.getrandbits(128), version=4)  # noqa: E731
    operation, operator = new(), new()
    pivots = [new() for _ in range(size // (4 if dense else 25))]
    targets = [new() for _ in range(size - 1 - len(pivots))]
    seen = {"last_observed_at": now, "evidence_source": "benchmark"}
    session.execute(insert(Operation), [{"id": operation, "name": f"Benchmark {size}"}])
    session.execute(
        insert(Host),
        [
            {"id": id_, "operation_id": operation, "hostname": f"h{n}", "primary_role": role, **seen}
            for n, (id_, role) in enumerate(
                [(operator, HostRole.OPERATOR)]
                + [(p, HostRole.PIVOT) for p in pivots]
                + [(t, HostRole.TARGET) for t in targets]
            )
        ],
    )
    networks, interfaces, tunnels, routes = [], [], [], []
    for n, pivot in enumerate(pivots):
        block = n if n % 4 and not dense else 0
        network = {"id": new(), "operation_id": operation, "cidr": f"10.{block // 250}.{block % 250}.0/24", **seen}
        networks.append(network)
        prefix = network["cidr"].removesuffix("0/24")
        members = [pivot, *targets[n :: len(pivots)]]
        interfaces += [
            {"id": new(), "host_id": host, "network_id": network["id"], "ip_address": f"{prefix}{i + 1}", **seen}
            for i, host in enumerate(members[:250])
        ]
        parent = operator if n < len(pivots) // 2 or n < 2 else pivots[n - len(pivots) // 2]
        kind, technology = KINDS[n % 3]
        if dense:
            routes.append(
                {"id": new(), "host_id": pivot, "destination": "0.0.0.0/0", "gateway": f"{prefix}2",
                 "network_id": None, "tunnel_id": None, "interface_name": "eth0", **seen}
            )  # fmt: skip
        tunnel = {
            "id": new(), "operation_id": operation, "source_host_id": parent, "target_host_id": pivot,
            "tunnel_type": kind, "technology": technology, "listener_port": 1080 + n,
            "state": TunnelState.DISCONNECTED if n % 10 == 9 else TunnelState.CONNECTED,
            "state_updated_at": now - timedelta(seconds=20), "last_verified_at": now, **seen,
        }  # fmt: skip
        if "forwards_to" in Tunnel.__table__.c:
            tunnel["forwards_to"] = f"{prefix}2:443" if kind is TunnelType.PORT_FORWARD else None
        tunnels += [tunnel, *({**tunnel, "id": new(), "listener_port": 9000 + n} for _ in range(2 * dense))]
        if technology is TunnelTechnology.LIGOLO:
            routes.append(
                {"id": new(), "host_id": parent, "destination": network["cidr"], "interface_name": f"tun{n}",
                 "gateway": None, "network_id": network["id"], "tunnel_id": tunnel["id"], **seen}
            )  # fmt: skip
    for model, rows in ((Network, networks), (NetworkInterface, interfaces), (Tunnel, tunnels), (RoutingEntry, routes)):
        session.execute(insert(model), rows)
    session.commit()
    return operation, operator, pivots, targets


def main() -> None:
    size = int(sys.argv[1]) if len(sys.argv) > 1 else 1000
    dense = "dense" in sys.argv
    url = require_safe_test_database_url(DatabaseTestSettings().test_database_url, get_settings().database_url)
    engine = create_engine(url)
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    sessions = sessionmaker(engine, autoflush=False, expire_on_commit=False)
    try:
        with sessions() as session:
            operation, operator, pivots, targets = fill(session, size, dense)
            token, _ = issue(session, GrantKind.SESSION, "benchmark", timedelta(hours=1))
            session.commit()
        app = create_app()

        def database() -> Any:
            with sessions() as session:
                yield session
                session.commit()

        app.dependency_overrides[get_db] = database
        client = TestClient(app, base_url="http://localhost", headers={"Authorization": f"Bearer {token}"})
        run(client, sessions, operation, operator, pivots, targets, size)
    finally:
        Base.metadata.drop_all(engine)
        engine.dispose()


def run(client: Any, sessions: Any, operation: Any, operator: Any, pivots: Any, targets: Any, size: int) -> None:
    common = {"operation_id": str(operation), "source_host_id": str(operator)}
    # Before this could be asked for, every host was listed in the address.
    listed = {"destination_host_ids": [str(h) for h in [*pivots, *targets]]}
    everyone = {"every_host": True} if "/api/v1/routes/reach" in client.app.openapi()["paths"] else listed
    questions = [
        ("reachable hosts", "/routes/reachable", common),
        ("five routes to one host", "/routes/alternatives", {**common, "destination_host_id": str(targets[0])}),
        ("weak points towards one host", "/routes/single-points-of-failure", {**common, "destination_host_ids": [str(targets[0])]}),
        ("weak points towards every host", "/routes/single-points-of-failure", {**common, **everyone}),
    ]
    known = {getattr(route, "path", "") for route in client.app.routes} | set(client.app.openapi()["paths"])
    if "/api/v1/routes/reach" in known:
        source = {"operation_id": str(operation), "source": f"host:{operator}"}
        questions += [
            ("overview of every host and network", "/routes/reach", source),
            ("explained routes to one host", "/routes/trace", {**source, "destination": f"host:{targets[0]}"}),
            ("explained dead end", "/routes/trace", {**source, "destination": f"host:{targets[9]}"}),
        ]
    print(f"{size} hosts{', dense' if 'dense' in sys.argv else ''}, milliseconds, median")
    print(f"{'':38}{'first':>9}{'repeated':>10}")
    for name, path, params in questions:
        first, again = [], []
        for _ in range(RUNS if size <= 1000 and "dense" not in sys.argv else 3):
            touch(sessions)
            first.append(ask(client, path, params))
            again.append(ask(client, path, params))
        print(f"{name:38}{statistics.median(first):9.1f}{statistics.median(again):10.1f}", flush=True)


def touch(sessions: Any) -> None:
    """Changes a record, so nothing worked out before can be used again."""
    with sessions() as session:
        session.execute(text("UPDATE hosts SET updated_at = now() WHERE hostname = 'h1'"))
        session.commit()


def ask(client: Any, path: str, params: Any) -> float:
    start = time.perf_counter()
    response = client.get(f"/api/v1{path}", params=params)
    elapsed = (time.perf_counter() - start) * 1000
    assert response.status_code == 200, response.text[:300]
    return elapsed


if __name__ == "__main__":
    main()
