"""Integration tests for the Phase 2 CRUD endpoints and the
deterministic tunnel-state rule. Requires a reachable Postgres (see
conftest.db_engine). Run inside the backend container:
`docker compose exec backend pytest`.
"""
import uuid
from datetime import datetime, timedelta, timezone


def test_create_and_fetch_operation(db_client) -> None:
    response = db_client.post("/api/v1/operations", json={"name": "Test Engagement"})
    assert response.status_code == 201
    body = response.json()
    assert body["name"] == "Test Engagement"
    assert body["status"] == "active"

    fetched = db_client.get(f"/api/v1/operations/{body['id']}")
    assert fetched.status_code == 200
    assert fetched.json()["id"] == body["id"]


def test_get_unknown_operation_returns_404(db_client) -> None:
    response = db_client.get(f"/api/v1/operations/{uuid.uuid4()}")
    assert response.status_code == 404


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
    assert response.json()["state"] == "unknown"
    return response.json()["id"]


def test_create_tunnel_and_report_state(db_client) -> None:
    operation_id = _create_operation(db_client)
    source_id = _create_host(db_client, operation_id, "operator-01")
    target_id = _create_host(db_client, operation_id, "pivot-01")
    tunnel_id = _create_tunnel(db_client, operation_id, source_id, target_id)

    report = db_client.patch(
        f"/api/v1/tunnels/{tunnel_id}/state",
        json={"state": "connected", "reporter": "manual-import"},
    )
    assert report.status_code == 200
    assert report.json() == {
        "applied": True,
        "reason": None,
        "tunnel_id": tunnel_id,
        "state": "connected",
    }


def test_stale_state_report_is_not_applied(db_client) -> None:
    """Core assertion for decision 3 of your Phase 0 approval
    (deterministic event handling): an older report must never silently
    overwrite a newer one, and must still be visible afterward."""
    operation_id = _create_operation(db_client)
    source_id = _create_host(db_client, operation_id, "operator-01")
    target_id = _create_host(db_client, operation_id, "pivot-01")
    tunnel_id = _create_tunnel(db_client, operation_id, source_id, target_id)

    now = datetime.now(timezone.utc)
    newer = db_client.patch(
        f"/api/v1/tunnels/{tunnel_id}/state",
        json={"state": "connected", "occurred_at": now.isoformat()},
    )
    assert newer.json()["applied"] is True

    stale = db_client.patch(
        f"/api/v1/tunnels/{tunnel_id}/state",
        json={"state": "disconnected", "occurred_at": (now - timedelta(minutes=5)).isoformat()},
    )
    assert stale.json()["applied"] is False
    assert stale.json()["state"] == "connected"  # unchanged by the stale report

    events = db_client.get(f"/api/v1/events?operation_id={operation_id}").json()
    assert any(e["payload"].get("applied") is False for e in events), "stale report must still be logged"


def test_route_analyze_shortest_path(db_client) -> None:
    operation_id = _create_operation(db_client)
    a = _create_host(db_client, operation_id, "a")
    b = _create_host(db_client, operation_id, "b")
    c = _create_host(db_client, operation_id, "c")
    tunnel_ab = _create_tunnel(db_client, operation_id, a, b)
    tunnel_bc = _create_tunnel(db_client, operation_id, b, c)
    db_client.patch(f"/api/v1/tunnels/{tunnel_ab}/state", json={"state": "connected"})
    db_client.patch(f"/api/v1/tunnels/{tunnel_bc}/state", json={"state": "connected"})

    response = db_client.post(
        "/api/v1/routes/analyze",
        json={"operation_id": operation_id, "source_host_id": a, "destination_host_id": c},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["reachable"] is True
    assert [hop["tunnel_id"] for hop in body["hops"]] == [tunnel_ab, tunnel_bc]


def test_route_analyze_unreachable_destination(db_client) -> None:
    operation_id = _create_operation(db_client)
    a = _create_host(db_client, operation_id, "a")
    isolated = _create_host(db_client, operation_id, "isolated")

    response = db_client.post(
        "/api/v1/routes/analyze",
        json={"operation_id": operation_id, "source_host_id": a, "destination_host_id": isolated},
    )
    assert response.status_code == 200
    assert response.json()["reachable"] is False
