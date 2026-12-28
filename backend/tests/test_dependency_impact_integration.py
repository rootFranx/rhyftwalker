"""Integration tests for GET /api/v1/dependencies/{tunnel_id}/impact
(Stage 3.3). Requires a reachable Postgres -- not executable in the
sandbox this was written in.

The underlying dependency_impact algorithm is already covered by
tests/test_dependency_impact.py against hand-built graphs; these tests
only exercise the HTTP/DB layer on top of it (tunnel/operation lookup,
404 handling, response shape).
"""
import uuid


def _create_operation(db_client) -> str:
    return db_client.post("/api/v1/operations", json={"name": "Op"}).json()["id"]


def _create_host(db_client, operation_id: str, hostname: str) -> str:
    response = db_client.post(
        "/api/v1/hosts",
        json={"operation_id": operation_id, "hostname": hostname, "primary_role": "pivot"},
    )
    assert response.status_code == 201
    return response.json()["id"]


def _create_tunnel(db_client, operation_id: str, source_id: str, target_id: str) -> str:
    response = db_client.post(
        "/api/v1/tunnels",
        json={
            "operation_id": operation_id,
            "tunnel_type": "socks",
            "technology": "manual",
            "source_host_id": source_id,
            "target_host_id": target_id,
        },
    )
    assert response.status_code == 201
    return response.json()["id"]


def _create_dependency(db_client, dependent_id: str, depends_on_id: str) -> None:
    response = db_client.post(
        "/api/v1/dependencies",
        json={
            "dependent_tunnel_id": dependent_id,
            "depends_on_tunnel_id": depends_on_id,
            "dependency_type": "routing",
        },
    )
    assert response.status_code == 201


def _setup_tunnels(db_client, count: int) -> list:
    """Creates `count` tunnels in one operation via a trivial host chain.
    dependency_impact only cares about Dependency rows between tunnel
    ids, not host connectivity, so the host wiring here is arbitrary."""
    operation_id = _create_operation(db_client)
    hosts = [_create_host(db_client, operation_id, f"h{i}") for i in range(count + 1)]
    return [_create_tunnel(db_client, operation_id, hosts[i], hosts[i + 1]) for i in range(count)]


def test_chain_impact_is_transitive(db_client) -> None:
    tunnel_a, tunnel_b, tunnel_c = _setup_tunnels(db_client, 3)
    _create_dependency(db_client, tunnel_a, tunnel_b)  # A depends on B
    _create_dependency(db_client, tunnel_b, tunnel_c)  # B depends on C

    response = db_client.get(f"/api/v1/dependencies/{tunnel_c}/impact")
    assert response.status_code == 200
    body = response.json()
    assert body["tunnel_id"] == tunnel_c
    assert set(body["impacted_tunnel_ids"]) == {tunnel_a, tunnel_b}


def test_diamond_dependency_impact(db_client) -> None:
    tunnel_a, tunnel_b, tunnel_c, tunnel_d = _setup_tunnels(db_client, 4)
    _create_dependency(db_client, tunnel_b, tunnel_a)  # B depends on A
    _create_dependency(db_client, tunnel_c, tunnel_a)  # C depends on A
    _create_dependency(db_client, tunnel_d, tunnel_b)  # D depends on B
    _create_dependency(db_client, tunnel_d, tunnel_c)  # D depends on C

    response = db_client.get(f"/api/v1/dependencies/{tunnel_a}/impact")
    assert response.status_code == 200
    assert set(response.json()["impacted_tunnel_ids"]) == {tunnel_b, tunnel_c, tunnel_d}


def test_tunnel_with_no_dependents_returns_empty_list(db_client) -> None:
    (tunnel_a,) = _setup_tunnels(db_client, 1)
    response = db_client.get(f"/api/v1/dependencies/{tunnel_a}/impact")
    assert response.status_code == 200
    assert response.json()["impacted_tunnel_ids"] == []


def test_nonexistent_tunnel_returns_404(db_client) -> None:
    response = db_client.get(f"/api/v1/dependencies/{uuid.uuid4()}/impact")
    assert response.status_code == 404


def test_invalid_uuid_is_rejected(db_client) -> None:
    response = db_client.get("/api/v1/dependencies/not-a-uuid/impact")
    assert response.status_code == 422
