"""Integration tests for the Phase 4 backend additions: networks and
interfaces, enrichment, operation isolation, tunnel timestamps, and
operation-wide dependency and event reads."""
import uuid
from datetime import datetime, timedelta, timezone

import pytest

API = "/api/v1"


def _post(client, path: str, body: dict, status: int = 201) -> dict:
    response = client.post(f"{API}{path}", json=body)
    assert response.status_code == status, response.text
    return response.json()


def _operation(client) -> str:
    return _post(client, "/operations", {"name": "Op"})["id"]


def _host(client, operation_id: str, hostname: str = "h") -> str:
    return _post(client, "/hosts", {"operation_id": operation_id, "hostname": hostname})["id"]


def _network(client, operation_id: str, cidr: str = "10.0.0.0/24", **extra) -> str:
    return _post(client, "/networks", {"operation_id": operation_id, "cidr": cidr, **extra})["id"]


def _tunnel_body(operation_id: str, source: str, target: str | None) -> dict:
    return {
        "operation_id": operation_id,
        "tunnel_type": "socks",
        "technology": "manual",
        "source_host_id": source,
        "target_host_id": target,
    }


def _tunnel(client, operation_id: str, source: str, target: str | None) -> str:
    return _post(client, "/tunnels", _tunnel_body(operation_id, source, target))["id"]


def _event_types(client, operation_id: str) -> list[str]:
    events = client.get(f"{API}/events", params={"operation_id": operation_id}).json()
    return [e["event_type"] for e in events]


# --- networks and interfaces ------------------------------------------------


def test_identical_cidrs_stay_separate_networks(db_client) -> None:
    op = _operation(db_client)
    first = _network(db_client, op, "192.168.1.0/24", label="behind pivot-a")
    second = _network(db_client, op, "192.168.1.0/24", label="behind pivot-b")
    wider = _network(db_client, op, "192.168.0.0/16")
    listed = db_client.get(f"{API}/networks", params={"operation_id": op}).json()
    assert {n["id"] for n in listed} == {first, second, wider}
    assert _event_types(db_client, op).count("network_added") == 3


@pytest.mark.parametrize("cidr", ["10.0.0.5/24", "not-a-network", "10.0.0.0/33"])
def test_invalid_cidr_is_rejected(db_client, cidr) -> None:
    op = _operation(db_client)
    _post(db_client, "/networks", {"operation_id": op, "cidr": cidr}, 422)


def test_network_update_keeps_omitted_fields_and_refuses_cidr(db_client) -> None:
    op = _operation(db_client)
    net = _network(db_client, op, label="dmz")
    updated = db_client.patch(f"{API}/networks/{net}", json={"is_target_scope": True})
    assert updated.status_code == 200
    assert (updated.json()["label"], updated.json()["is_target_scope"]) == ("dmz", True)
    assert db_client.patch(f"{API}/networks/{net}", json={"cidr": "10.9.0.0/24"}).status_code == 422
    assert db_client.get(f"{API}/networks/{net}").json()["cidr"] == "10.0.0.0/24"


def test_interface_lifecycle_and_operation_scoped_listing(db_client) -> None:
    op, other = _operation(db_client), _operation(db_client)
    host, foreign = _host(db_client, op), _host(db_client, other)
    net = _network(db_client, op)
    created = _post(db_client, "/network-interfaces", {"host_id": host, "ip_address": "10.0.0.7"})
    assert created["network_id"] is None
    _post(db_client, "/network-interfaces", {"host_id": foreign, "ip_address": "10.0.0.8"})

    patched = db_client.patch(
        f"{API}/network-interfaces/{created['id']}",
        json={"network_id": net, "interface_name": "eth1"},
    )
    assert patched.status_code == 200, patched.text
    listed = db_client.get(f"{API}/network-interfaces", params={"operation_id": op}).json()
    assert [(i["id"], i["network_id"], i["interface_name"]) for i in listed] == [
        (created["id"], net, "eth1")
    ]
    assert {"interface_added", "interface_updated"} <= set(_event_types(db_client, op))


def test_interface_address_must_be_valid_and_inside_its_network(db_client) -> None:
    op = _operation(db_client)
    host, net = _host(db_client, op), _network(db_client, op)
    body = {"host_id": host, "network_id": net}
    _post(db_client, "/network-interfaces", {**body, "ip_address": "10.0.0.300"}, 422)
    outside = _post(db_client, "/network-interfaces", {**body, "ip_address": "10.0.1.1"}, 422)
    assert "not inside" in outside["detail"]
    _post(db_client, "/network-interfaces", {**body, "ip_address": "fe80::1"}, 422)


# --- operation isolation ----------------------------------------------------


def test_missing_references_are_404_not_500(db_client) -> None:
    op, missing = _operation(db_client), str(uuid.uuid4())
    host = _host(db_client, op)
    _post(db_client, "/hosts", {"operation_id": missing}, 404)
    _post(db_client, "/networks", {"operation_id": missing, "cidr": "10.0.0.0/24"}, 404)
    _post(db_client, "/tunnels", _tunnel_body(op, missing, host), 404)
    _post(db_client, "/tunnels", _tunnel_body(op, host, missing), 404)
    _post(db_client, "/network-interfaces", {"host_id": missing, "ip_address": "10.0.0.1"}, 404)
    dependency = {"dependent_tunnel_id": missing, "depends_on_tunnel_id": missing}
    _post(db_client, "/dependencies", {**dependency, "dependency_type": "routing"}, 404)


def test_cross_operation_references_are_rejected(db_client) -> None:
    op, other = _operation(db_client), _operation(db_client)
    a, b = _host(db_client, op, "a"), _host(db_client, op, "b")
    x, y = _host(db_client, other, "x"), _host(db_client, other, "y")
    _post(db_client, "/tunnels", _tunnel_body(op, a, x), 422)
    _post(db_client, "/tunnels", _tunnel_body(op, x, a), 422)
    interface = {"host_id": a, "network_id": _network(db_client, other), "ip_address": "10.0.0.1"}
    _post(db_client, "/network-interfaces", interface, 422)

    mine, theirs = _tunnel(db_client, op, a, b), _tunnel(db_client, other, x, y)
    dependency = {"dependent_tunnel_id": mine, "depends_on_tunnel_id": theirs}
    _post(db_client, "/dependencies", {**dependency, "dependency_type": "routing"}, 422)
    retarget = db_client.patch(f"{API}/tunnels/{mine}", json={"target_host_id": x})
    assert retarget.status_code == 422


def test_self_references_and_duplicate_dependencies_are_rejected(db_client) -> None:
    op = _operation(db_client)
    a, b = _host(db_client, op, "a"), _host(db_client, op, "b")
    _post(db_client, "/tunnels", _tunnel_body(op, a, a), 422)
    t1, t2 = _tunnel(db_client, op, a, b), _tunnel(db_client, op, a, b)
    body = {"dependent_tunnel_id": t1, "depends_on_tunnel_id": t2, "dependency_type": "routing"}
    _post(db_client, "/dependencies", {**body, "depends_on_tunnel_id": t1}, 422)
    _post(db_client, "/dependencies", body)
    _post(db_client, "/dependencies", body, 409)


# --- hosts and tunnels ------------------------------------------------------


def test_host_enrichment_is_partial_and_audited(db_client) -> None:
    op = _operation(db_client)
    host = _host(db_client, op, "web-01")
    updated = db_client.patch(f"{API}/hosts/{host}", json={"primary_role": "pivot"})
    assert updated.status_code == 200, updated.text
    assert (updated.json()["hostname"], updated.json()["primary_role"]) == ("web-01", "pivot")
    db_client.patch(f"{API}/hosts/{host}", json={"primary_role": "pivot"})  # no change
    assert _event_types(db_client, op).count("host_updated") == 1
    assert db_client.patch(f"{API}/hosts/{host}", json={"hostname": "  "}).status_code == 422
    assert db_client.patch(f"{API}/hosts/{uuid.uuid4()}", json={}).status_code == 404


def test_listener_can_later_gain_a_target(db_client) -> None:
    op = _operation(db_client)
    a, b = _host(db_client, op, "a"), _host(db_client, op, "b")
    tunnel = _tunnel(db_client, op, a, None)
    updated = db_client.patch(
        f"{API}/tunnels/{tunnel}", json={"target_host_id": b, "listener_port": 1080}
    )
    assert updated.status_code == 200, updated.text
    assert (updated.json()["target_host_id"], updated.json()["listener_port"]) == (b, 1080)
    assert db_client.patch(f"{API}/tunnels/{tunnel}", json={"target_host_id": a}).status_code == 422
    assert db_client.patch(f"{API}/tunnels/{tunnel}", json={"listener_port": 0}).status_code == 422
    assert db_client.patch(f"{API}/tunnels/{tunnel}", json={"state": "connected"}).status_code == 422


def test_tunnel_exposes_state_time_and_never_claims_verification(db_client) -> None:
    op = _operation(db_client)
    tunnel = _tunnel(db_client, op, _host(db_client, op, "a"), _host(db_client, op, "b"))
    fresh = db_client.get(f"{API}/tunnels/{tunnel}").json()
    assert (fresh["state_updated_at"], fresh["last_verified_at"]) == (None, None)

    observed = datetime.now(timezone.utc) - timedelta(hours=1)
    db_client.patch(
        f"{API}/tunnels/{tunnel}/state",
        json={"state": "connected", "occurred_at": observed.isoformat()},
    )
    reported = db_client.get(f"{API}/tunnels/{tunnel}").json()
    assert datetime.fromisoformat(reported["state_updated_at"]) == observed
    assert reported["last_verified_at"] is None  # a manual report is not a probe


@pytest.mark.parametrize(
    "occurred_at",
    ["2026-01-01T00:00:00", (datetime.now(timezone.utc) + timedelta(days=1)).isoformat()],
    ids=["no-offset", "future"],
)
def test_unorderable_report_times_are_rejected(db_client, occurred_at) -> None:
    op = _operation(db_client)
    tunnel = _tunnel(db_client, op, _host(db_client, op, "a"), _host(db_client, op, "b"))
    response = db_client.patch(
        f"{API}/tunnels/{tunnel}/state", json={"state": "connected", "occurred_at": occurred_at}
    )
    assert response.status_code == 422


# --- operation-wide reads ---------------------------------------------------


def test_dependencies_are_listed_per_operation(db_client) -> None:
    expected = {}
    for _ in range(2):
        op = _operation(db_client)
        a, b = _host(db_client, op, "a"), _host(db_client, op, "b")
        t1, t2 = _tunnel(db_client, op, a, b), _tunnel(db_client, op, a, b)
        body = {"dependent_tunnel_id": t1, "depends_on_tunnel_id": t2}
        expected[op] = _post(db_client, "/dependencies", {**body, "dependency_type": "process"})
        assert "dependency_declared" in _event_types(db_client, op)
    for op, dependency in expected.items():
        listed = db_client.get(f"{API}/dependencies", params={"operation_id": op}).json()
        assert listed == [dependency]


def test_events_page_backwards_without_gaps(db_client) -> None:
    op = _operation(db_client)
    for i in range(4):
        _host(db_client, op, f"h{i}")
    params = {"operation_id": op, "limit": 2}
    seen: list[int] = []
    while True:
        cursor = {"before_id": seen[-1]} if seen else {}
        page = db_client.get(f"{API}/events", params={**params, **cursor}).json()
        if not page:
            break
        seen += [e["id"] for e in page]
    assert len(seen) == 5 and seen == sorted(seen, reverse=True)


def test_lists_keep_their_order_when_a_record_is_updated(db_client):
    op = _operation(db_client)
    source, target = _host(db_client, op, "a"), _host(db_client, op, "b")
    for _ in range(4):
        _tunnel(db_client, op, source, target)

    def listed() -> list[dict]:
        return db_client.get(f"{API}/tunnels", params={"operation_id": op}).json()

    before = [t["id"] for t in listed()]
    assert before == [t["id"] for t in sorted(listed(), key=lambda t: (t["created_at"], t["id"]))]
    for tunnel_id in before[:2]:
        response = db_client.patch(
            f"{API}/tunnels/{tunnel_id}/state", json={"state": "connected", "reporter": "me"}
        )
        assert response.status_code == 200, response.text
    assert [t["id"] for t in listed()] == before
