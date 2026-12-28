"""Backward-compatibility check for GET /api/v1/routes/reachable, which
had no dedicated test before Stage 3.3 even though app/api/v1/routes.py
was fully rewritten in Stage 3.2 to add the two new endpoints.

/analyze is deliberately not re-tested here: it already has dedicated
coverage in tests/test_operations_hosts_tunnels.py
(test_route_analyze_shortest_path, test_route_analyze_unreachable_destination),
and the full suite passing alongside these new Stage 3.3 tests is itself
the backward-compatibility evidence for that endpoint -- adding a
duplicate test for it here was avoided per Stage 3.3 scope.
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


def test_reachable_returns_all_descendants(db_client) -> None:
    operation_id = _create_operation(db_client)
    a = _create_host(db_client, operation_id, "a")
    b = _create_host(db_client, operation_id, "b")
    c = _create_host(db_client, operation_id, "c")
    t_ab = _create_tunnel(db_client, operation_id, a, b)
    t_bc = _create_tunnel(db_client, operation_id, b, c)
    db_client.patch(f"/api/v1/tunnels/{t_ab}/state", json={"state": "connected"})
    db_client.patch(f"/api/v1/tunnels/{t_bc}/state", json={"state": "connected"})

    response = db_client.get(
        "/api/v1/routes/reachable", params={"operation_id": operation_id, "source_host_id": a}
    )
    assert response.status_code == 200
    body = response.json()
    assert body["source_host_id"] == a
    assert set(body["reachable_host_ids"]) == {a, b, c}


def test_reachable_unknown_source_returns_404(db_client) -> None:
    operation_id = _create_operation(db_client)
    response = db_client.get(
        "/api/v1/routes/reachable",
        params={"operation_id": operation_id, "source_host_id": str(uuid.uuid4())},
    )
    assert response.status_code == 404
