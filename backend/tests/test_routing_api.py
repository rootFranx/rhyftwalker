"""Routes asked for over HTTP, from what operators and tools put in the database."""
import uuid

import pytest
from sqlalchemy import text

from app.routing import facts
from tests.api import API, Api


@pytest.fixture
def api(db_client) -> Api:
    return Api(db_client)


@pytest.fixture
def office(api):
    """operator =socks=> pivot, on a network with db. Ids by name."""
    net = api.network("10.5.0.0/24")
    ids = {name: api.host(name) for name in ("operator", "pivot", "db")}
    for name, address in (("pivot", "10.5.0.1"), ("db", "10.5.0.20")):
        api.post("/network-interfaces", host_id=ids[name], network_id=net, ip_address=address)
    ids |= {"net": net, "tunnel": api.tunnel(ids["operator"], ids["pivot"])}
    api.patch(f"/tunnels/{ids['tunnel']}/state", state="connected")
    return ids


def trace(api, source, destination, **options):
    return api.get("/routes/trace", source=source, destination=destination, **options)


def refused(api, path: str, **params) -> int:
    return api.client.get(f"{API}/routes{path}", params={"operation_id": api.operation, **params}).status_code


def test_a_host_behind_a_pivot_is_reachable_everywhere_it_is_asked(api, office) -> None:
    """The gap in the first engine: it did not know the pivot's network."""
    source, target = office["operator"], office["db"]
    [found] = trace(api, f"host:{source}", f"host:{target}")["interpretations"]
    assert found["outcome"] == "reachable"
    steps = found["routes"][0]["steps"]
    assert [step["kind"] for step in steps] == ["tunnel", "attached", "delivery"]
    assert steps[0]["tunnel_id"] == office["tunnel"]
    assert {item["type"] for step in steps for item in step["evidence"]} == {"tunnel", "interface"}
    assert target in api.get("/routes/reachable", source_host_id=source)["reachable_host_ids"]
    best = api.get("/routes/alternatives", source_host_id=source, destination_host_id=target)["alternatives"][0]
    assert best["nodes"] == [source, office["pivot"], target]
    assert [(hop["tunnel_id"], hop["network_id"]) for hop in best["hops"]] == [
        (office["tunnel"], None), (None, office["net"]),
    ]  # fmt: skip
    weak = api.get("/routes/single-points-of-failure", source_host_id=source, destination_host_ids=[target])
    assert [item["host_id"] for item in weak["single_point_of_failure_hosts"]] == [office["pivot"]]
    assert api.get("/routes/single-points-of-failure", source_host_id=source, every_host=True) == api.get(
        "/routes/single-points-of-failure", source_host_id=source, destination_host_ids=[target, office["pivot"]]
    )


def test_reach_lists_every_host_and_network(api, office) -> None:
    lost = api.host("lost")
    found = api.get("/routes/reach", source=f"host:{office['operator']}")
    assert {item["id"]: item["outcome"] for item in found["hosts"]} == {
        office["operator"]: "reachable", office["pivot"]: "reachable", office["db"]: "reachable", lost: "unreachable",
    }  # fmt: skip
    [network] = found["networks"]
    assert (network["outcome"], network["tunnel_ids"]) == ("reachable", [office["tunnel"]])


def test_a_manual_forward_says_where_it_leads(api, office) -> None:
    operator, pivot = office["operator"], office["pivot"]
    api.patch(f"/tunnels/{office['tunnel']}/state", state="disconnected")
    body = {
        "operation_id": api.operation, "tunnel_type": "port_forward", "technology": "manual", "source_host_id": operator,
        "target_host_id": pivot, "listener_port": 8443, "listener_address": "127.0.0.1",
    }  # fmt: skip
    api.post("/tunnels", 422, **body, forwards_to="somewhere")
    api.post("/tunnels", 422, **{**body, "listener_address": "a b"})
    forward = api.post("/tunnels", **body, forwards_to="10.5.0.20:443")
    assert forward["confirmed_fields"].count("forwards_to") == 1
    api.patch(f"/tunnels/{forward['id']}/state", state="connected")
    ask = lambda **o: trace(api, f"host:{operator}", "10.5.0.20", **o)["interpretations"][0]["outcome"]  # noqa: E731
    assert (ask(), ask(port=443), ask(port=80)) == ("port_only", "reachable", "unreachable")
    api.patch(f"/tunnels/{forward['id']}", forwards_to="10.5.0.20:80")
    assert (ask(port=443), ask(port=80)) == ("unreachable", "reachable")


def test_a_rejected_record_carries_nothing(api, office, db_session) -> None:
    db_session.execute(text("UPDATE tunnels SET review_status = 'rejected'"))
    db_session.commit()
    [found] = trace(api, f"host:{office['operator']}", f"host:{office['db']}")["interpretations"]
    assert (found["outcome"], found["reasons"][0]["code"]) == ("unreachable", "source_isolated")


def test_places_that_do_not_exist(api, office) -> None:
    source = f"host:{office['operator']}"
    assert refused(api, "/trace", source=f"host:{uuid.uuid4()}", destination=source) == 404
    assert refused(api, "/trace", source=source, destination=f"network:{uuid.uuid4()}") == 404
    assert refused(api, "/trace", source="operator", destination=source) == 404
    assert refused(api, "/trace", source=source, destination="10.0.0.1", port=70000) == 422
    assert refused(api, "/reach", source=f"network:{uuid.uuid4()}") == 404
    assert "No recorded host" in trace(api, source, "nobody")["detail"]


def test_another_operations_records_are_not_used(api, db_client, office) -> None:
    other = Api(db_client)
    assert refused(other, "/trace", source=f"host:{office['operator']}", destination="10.5.0.20") == 404
    stranger = other.host("stranger")
    assert trace(other, f"host:{stranger}", "10.5.0.20")["interpretations"] == []


def test_records_are_read_once_and_again_after_any_change(api, office, db_session, monkeypatch) -> None:
    source = office["operator"]
    reads = []
    load = facts.load
    monkeypatch.setattr(facts, "load", lambda *args: reads.append(1) or load(*args))
    ask = lambda: api.get("/routes/reach", source=f"host:{source}")  # noqa: E731
    ask()
    first = len(reads)
    ask()
    trace(api, f"host:{source}", "10.5.0.20")
    assert len(reads) == first
    changes = [
        lambda: api.patch(f"/hosts/{office['db']}", hostname="renamed"),
        lambda: api.patch(f"/tunnels/{office['tunnel']}/state", state="unknown"),
        lambda: api.network("10.6.0.0/24"),
        lambda: api.tunnel(office["pivot"], office["db"]),
        # Not through the API, and without a new updated_at.
        lambda: (db_session.execute(text("UPDATE network_interfaces SET stale_since = now()")), db_session.commit()),
    ]
    for change in changes:
        change()
        before = len(reads)
        ask()
        assert len(reads) == before + 1
