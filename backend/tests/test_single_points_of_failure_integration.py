"""Integration tests for GET /api/v1/routes/single-points-of-failure
(Stage 3.3). Requires a reachable Postgres -- not executable in the
sandbox this was written in.

The underlying single_points_of_failure algorithm is already covered by
tests/test_single_points_of_failure.py against hand-built graphs; these
tests only exercise the HTTP/DB layer on top of it.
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


def _set_state(db_client, tunnel_id: str, state: str) -> None:
    response = db_client.patch(f"/api/v1/tunnels/{tunnel_id}/state", json={"state": state})
    assert response.status_code == 200


def test_linear_topology_reports_every_hop_as_spof(db_client) -> None:
    operation_id = _create_operation(db_client)
    a = _create_host(db_client, operation_id, "a")
    b = _create_host(db_client, operation_id, "b")
    c = _create_host(db_client, operation_id, "c")
    d = _create_host(db_client, operation_id, "d")
    t_ab = _create_tunnel(db_client, operation_id, a, b)
    t_bc = _create_tunnel(db_client, operation_id, b, c)
    t_cd = _create_tunnel(db_client, operation_id, c, d)
    for t in (t_ab, t_bc, t_cd):
        _set_state(db_client, t, "connected")

    response = db_client.get(
        "/api/v1/routes/single-points-of-failure",
        params={"operation_id": operation_id, "source_host_id": a, "destination_host_ids": [d]},
    )
    assert response.status_code == 200
    body = response.json()
    assert {h["host_id"] for h in body["single_point_of_failure_hosts"]} == {b, c}
    assert {t["tunnel_id"] for t in body["single_point_of_failure_tunnels"]} == {t_ab, t_bc, t_cd}
    assert body["already_unreachable_destination_host_ids"] == []


def test_redundant_topology_has_no_single_points_of_failure(db_client) -> None:
    operation_id = _create_operation(db_client)
    a = _create_host(db_client, operation_id, "a")
    b = _create_host(db_client, operation_id, "b")
    c = _create_host(db_client, operation_id, "c")
    d = _create_host(db_client, operation_id, "d")
    for src, dst in [(a, b), (b, d), (a, c), (c, d)]:
        tunnel_id = _create_tunnel(db_client, operation_id, src, dst)
        _set_state(db_client, tunnel_id, "connected")

    response = db_client.get(
        "/api/v1/routes/single-points-of-failure",
        params={"operation_id": operation_id, "source_host_id": a, "destination_host_ids": [d]},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["single_point_of_failure_hosts"] == []
    assert body["single_point_of_failure_tunnels"] == []


def test_already_unreachable_destination_is_separated_from_spof_results(db_client) -> None:
    operation_id = _create_operation(db_client)
    a = _create_host(db_client, operation_id, "a")
    b = _create_host(db_client, operation_id, "b")
    isolated = _create_host(db_client, operation_id, "isolated")
    t_ab = _create_tunnel(db_client, operation_id, a, b)
    _set_state(db_client, t_ab, "connected")

    response = db_client.get(
        "/api/v1/routes/single-points-of-failure",
        params={
            "operation_id": operation_id,
            "source_host_id": a,
            "destination_host_ids": [b, isolated],
        },
    )
    assert response.status_code == 200
    body = response.json()
    assert body["already_unreachable_destination_host_ids"] == [isolated]
    assert {t["tunnel_id"] for t in body["single_point_of_failure_tunnels"]} == {t_ab}


def test_missing_destination_host_ids_returns_vacuous_response(db_client) -> None:
    operation_id = _create_operation(db_client)
    a = _create_host(db_client, operation_id, "a")

    response = db_client.get(
        "/api/v1/routes/single-points-of-failure",
        params={"operation_id": operation_id, "source_host_id": a},
    )
    assert response.status_code == 200
    assert response.json() == {
        "source_host_id": a,
        "already_unreachable_destination_host_ids": [],
        "single_point_of_failure_hosts": [],
        "single_point_of_failure_tunnels": [],
    }


def test_source_not_in_operation_returns_404(db_client) -> None:
    """A host that is real, but belongs to a different operation, is
    absent from *this* operation's graph -- the same 404 path as a
    source_host_id that was never created at all."""
    operation_id = _create_operation(db_client)
    other_operation_id = _create_operation(db_client)
    foreign_host = _create_host(db_client, other_operation_id, "foreign")

    response = db_client.get(
        "/api/v1/routes/single-points-of-failure",
        params={"operation_id": operation_id, "source_host_id": foreign_host},
    )
    assert response.status_code == 404


def test_invalid_uuid_is_rejected(db_client) -> None:
    response = db_client.get(
        "/api/v1/routes/single-points-of-failure",
        params={"operation_id": "not-a-uuid", "source_host_id": str(uuid.uuid4())},
    )
    assert response.status_code == 422
