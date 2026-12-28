"""Integration tests for GET /api/v1/routes/alternatives (Stage 3.3).
Requires a reachable Postgres (see conftest.db_client) -- not
executable in the sandbox this was written in; see
docs/development/PHASE_3_LOG.md.

The underlying alternative_paths algorithm is already covered by
tests/test_alternative_paths.py against hand-built graphs; these tests
only exercise the HTTP/DB layer on top of it (query parameter
handling, status codes, response shape), not the algorithm's own
correctness, to avoid duplicating Stage 3.1's coverage.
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
    assert response.json()["applied"] is True


def test_alternatives_returns_paths_ordered_by_cost(db_client) -> None:
    operation_id = _create_operation(db_client)
    a = _create_host(db_client, operation_id, "a")
    b = _create_host(db_client, operation_id, "b")
    c = _create_host(db_client, operation_id, "c")
    d = _create_host(db_client, operation_id, "d")
    t_ab = _create_tunnel(db_client, operation_id, a, b)
    t_bd = _create_tunnel(db_client, operation_id, b, d)
    t_ac = _create_tunnel(db_client, operation_id, a, c)
    t_cd = _create_tunnel(db_client, operation_id, c, d)
    _set_state(db_client, t_ab, "connected")
    _set_state(db_client, t_bd, "connected")
    _set_state(db_client, t_cd, "connected")
    # t_ac deliberately left at its default "unknown" state, making a-c-d the pricier path.

    response = db_client.get(
        "/api/v1/routes/alternatives",
        params={"operation_id": operation_id, "source_host_id": a, "destination_host_id": d},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["reachable"] is True
    assert len(body["alternatives"]) == 2
    assert body["alternatives"][0]["nodes"] == [a, b, d]
    assert body["alternatives"][1]["nodes"] == [a, c, d]
    assert body["alternatives"][0]["total_cost"] < body["alternatives"][1]["total_cost"]


def test_alternatives_k_limits_results(db_client) -> None:
    operation_id = _create_operation(db_client)
    a = _create_host(db_client, operation_id, "a")
    b = _create_host(db_client, operation_id, "b")
    c = _create_host(db_client, operation_id, "c")
    d = _create_host(db_client, operation_id, "d")
    for src, dst in [(a, b), (b, d), (a, c), (c, d)]:
        tunnel_id = _create_tunnel(db_client, operation_id, src, dst)
        _set_state(db_client, tunnel_id, "connected")

    response = db_client.get(
        "/api/v1/routes/alternatives",
        params={"operation_id": operation_id, "source_host_id": a, "destination_host_id": d, "k": 1},
    )
    assert response.status_code == 200
    assert len(response.json()["alternatives"]) == 1


def test_alternatives_k_out_of_bounds_is_rejected(db_client) -> None:
    operation_id = _create_operation(db_client)
    a = _create_host(db_client, operation_id, "a")
    b = _create_host(db_client, operation_id, "b")

    too_low = db_client.get(
        "/api/v1/routes/alternatives",
        params={"operation_id": operation_id, "source_host_id": a, "destination_host_id": b, "k": 0},
    )
    assert too_low.status_code == 422

    too_high = db_client.get(
        "/api/v1/routes/alternatives",
        params={"operation_id": operation_id, "source_host_id": a, "destination_host_id": b, "k": 21},
    )
    assert too_high.status_code == 422


def test_alternatives_invalid_uuid_is_rejected(db_client) -> None:
    response = db_client.get(
        "/api/v1/routes/alternatives",
        params={
            "operation_id": "not-a-uuid",
            "source_host_id": str(uuid.uuid4()),
            "destination_host_id": str(uuid.uuid4()),
        },
    )
    assert response.status_code == 422


def test_alternatives_unreachable_destination_returns_empty_not_an_error(db_client) -> None:
    operation_id = _create_operation(db_client)
    a = _create_host(db_client, operation_id, "a")
    isolated = _create_host(db_client, operation_id, "isolated")  # no tunnel at all

    response = db_client.get(
        "/api/v1/routes/alternatives",
        params={"operation_id": operation_id, "source_host_id": a, "destination_host_id": isolated},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["reachable"] is False
    assert body["alternatives"] == []
    assert body["detail"] is not None


def test_alternatives_nonexistent_destination_is_graceful_not_404(db_client) -> None:
    """Deliberately mirrors /analyze: a destination that doesn't exist at
    all (not merely unreachable) still returns a structured 200, not a
    404 -- this endpoint has no existence-checking layer, by design."""
    operation_id = _create_operation(db_client)
    a = _create_host(db_client, operation_id, "a")

    response = db_client.get(
        "/api/v1/routes/alternatives",
        params={"operation_id": operation_id, "source_host_id": a, "destination_host_id": str(uuid.uuid4())},
    )
    assert response.status_code == 200
    assert response.json()["reachable"] is False
