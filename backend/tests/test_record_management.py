"""Archiving, deleting, removing and correcting, and the trail each leaves."""
from datetime import datetime, timezone

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.events.bus import ACTOR
from app.ingest.reconcile import reconcile
from app.ingest.records import ObservedHost, ObservedInterface, Snapshot, Source
from app.integrations.poller import IntegrationPoller
from app.models import Base, DiscoveryJob, JobKind, JobStatus, SourceKind
from tests.api import API, Api

CHISEL = {"kind": "chisel", "name": "c", "config": {"url": "http://127.0.0.1:1", "log_file": "c.log"}}


@pytest.fixture
def api(db_client) -> Api:
    return Api(db_client)


def change(api: Api, expected: int = 200, **body):
    response = api.client.patch(f"{API}/operations/{api.operation}", json=body)
    assert response.status_code == expected, response.text
    return response.json()


def delete(api: Api, path: str, status: int = 204):
    response = api.client.delete(f"{API}{path}")
    assert response.status_code == status, response.text
    return response.json() if response.content else None


def scan(api: Api, session, address: str = "10.0.0.5") -> str:
    snapshot = Snapshot(
        source=Source(SourceKind.DISCOVERY, "scope:1", "scan of 10.0.0.0/24"),
        observed_at=datetime.now(timezone.utc),
        hosts=[ObservedHost(key=address, observed_name=address)],
        interfaces=[ObservedInterface(host_key=address, address=address, cidr="10.0.0.0/24")],
    )
    # Tests share one session with the API; a scan has its own, with no caller.
    actor = session.info.pop(ACTOR, None)
    reconcile(session, api.operation, snapshot)
    session.commit()
    session.info[ACTOR] = actor
    return next(h["id"] for h in api.get("/hosts") if h["observed_name"] == address)


# -- operations ---------------------------------------------------------------


def test_an_operation_can_be_renamed(api) -> None:
    assert api.patch(f"/operations/{api.operation}", name="  Better  ")["name"] == "Better"
    api.patch(f"/operations/{api.operation}", name="Better")
    [event] = api.events("operation_renamed")
    assert event["payload"]["previous"] == {"name": "Op"} and event["entity_id"] == api.operation
    api.patch(f"/operations/{api.operation}", 422, name=" ")


def test_an_archived_operation_is_kept_whole_and_cannot_be_changed(api, db_session) -> None:
    host, other, spare = api.host("a"), api.host("b"), api.host("c")
    network = api.network("10.0.0.0/24")
    first, second = api.tunnel(host, other), api.tunnel(other, host)
    link = api.post("/dependencies", dependent_tunnel_id=first, depends_on_tunnel_id=second, dependency_type="routing")
    scanned = scan(api, db_session)
    scope = api.post("/discovery/scopes", operation_id=api.operation, cidr="10.0.0.0/30", network_id=network, authorised=True)
    tool = api.post("/integrations", operation_id=api.operation, host_id=host, **CHISEL)
    before = {p: api.get(p) for p in ("/hosts", "/networks", "/network-interfaces", "/tunnels", "/dependencies")}

    change(api, status="archived")
    op = {"operation_id": api.operation}
    refused = [
        ("PATCH", f"/operations/{api.operation}", {"name": "x"}),
        ("POST", "/hosts", {**op, "hostname": "x"}),
        ("PATCH", f"/hosts/{host}", {"hostname": "x"}),
        ("POST", "/networks", {**op, "cidr": "10.9.0.0/24"}),
        ("PATCH", f"/networks/{network}", {"label": "x"}),
        ("POST", "/network-interfaces", {"host_id": host, "ip_address": "10.0.0.9"}),
        ("POST", "/tunnels", {**op, "source_host_id": host, "tunnel_type": "socks", "technology": "manual"}),
        ("PATCH", f"/tunnels/{first}", {"listener_port": 1}),
        ("PATCH", f"/tunnels/{first}/state", {"state": "connected"}),
        ("PATCH", f"/dependencies/{link['id']}", {"dependency_type": "process"}),
        ("DELETE", f"/dependencies/{link['id']}", None),
        ("DELETE", f"/records/host/{spare}", None),
        ("POST", "/review", {**op, "action": "accept", "items": [{"type": "host", "id": scanned}]}),
        ("POST", "/discovery/scopes", {**op, "cidr": "10.0.0.0/30", "authorised": True}),
        ("PATCH", f"/discovery/scopes/{scope['id']}", {"enabled": False}),
        ("DELETE", f"/discovery/scopes/{scope['id']}", None),
        ("POST", "/discovery/jobs", {**op, "kind": "local"}),
        ("PATCH", f"/integrations/{tool['id']}", {"name": "x"}),
        ("POST", f"/integrations/{tool['id']}/check", None),
        ("DELETE", f"/integrations/{tool['id']}", None),
    ]
    for method, path, body in refused:
        response = api.client.request(method, f"{API}{path}", json=body)
        assert response.status_code == 409, (method, path, response.text)
        assert "archived" in response.text, (method, path, response.text)
    assert {p: api.get(p) for p in before} == before

    change(api, status="active")
    api.patch(f"/hosts/{host}", hostname="changed")
    assert [e["event_type"] for e in api.events("operation_archived", "operation_restored")] == [
        "operation_archived", "operation_restored",
    ]  # fmt: skip


def test_the_tools_of_an_archived_operation_are_left_alone(api, session_factory, integration_files) -> None:
    api.post("/integrations", operation_id=api.operation, host_id=api.host(), **CHISEL)
    poller = IntegrationPoller(session_factory, integration_files)
    asked = []
    poller._pool.submit = lambda _run, id_: asked.append(id_)
    change(api, status="archived")
    poller._schedule()
    assert asked == []
    change(api, status="active")
    poller._schedule()
    assert len(asked) == 1


def test_an_operation_is_not_archived_under_a_running_job(api, db_session) -> None:
    job = DiscoveryJob(operation_id=api.operation, kind=JobKind.LOCAL, status=JobStatus.RUNNING)
    db_session.add(job)
    db_session.commit()
    assert "running" in change(api, 409, status="archived")["detail"]


def erase(api: Api, status: int = 204, **body):
    response = api.client.post(f"{API}/operations/{api.operation}/delete", json=body)
    assert response.status_code == status, response.text


def rows_of(session, operation: str) -> dict[str, int]:
    """Every table with an operation_id, so one added later cannot be forgotten."""
    found = {}
    for table in Base.metadata.sorted_tables:
        if "operation_id" in table.c and table.name != "events":
            query = text(f"SELECT count(*) FROM {table.name} WHERE operation_id = :id")
            found[table.name] = session.execute(query, {"id": operation}).scalar_one()
    return found


def fill(api: Api, session) -> None:
    host, other = api.host("a"), api.host("b")
    first, second = api.tunnel(host, other), api.tunnel(other, host)
    api.post("/dependencies", dependent_tunnel_id=first, depends_on_tunnel_id=second, dependency_type="routing")
    api.post("/network-interfaces", host_id=host, ip_address="10.0.0.9")
    api.post("/discovery/scopes", operation_id=api.operation, cidr="10.0.0.0/30", authorised=True)
    api.post("/integrations", operation_id=api.operation, host_id=host, **CHISEL)
    scan(api, session)


def test_deleting_needs_the_operation_archived_and_its_name(api) -> None:
    erase(api, 409, confirm_name="Op")
    change(api, status="archived")
    erase(api, 409, confirm_name="op")
    erase(api, 422)
    assert api.client.get(f"{API}/operations/{api.operation}").status_code == 200


def test_deleting_removes_the_records_and_keeps_the_history(api, db_session) -> None:
    kept = Api(api.client)
    kept.host("untouched")
    fill(api, db_session)
    counts = api.client.get(f"{API}/operations/{api.operation}/contents").json()
    assert counts["hosts"] == 3 and counts["interfaces"] == 2 and counts["dependencies"] == 1
    history = api.events()
    change(api, status="archived")
    erase(api, confirm_name="Op")

    assert set(rows_of(db_session, api.operation).values()) == {0}
    assert db_session.execute(text("SELECT count(*) FROM dependencies")).scalar_one() == 0
    assert api.client.get(f"{API}/operations/{api.operation}").status_code == 404
    assert api.events()[: len(history)] == history
    [deleted] = api.client.get(f"{API}/operations/deleted").json()
    assert (deleted["name"], deleted["history_kept"], deleted["deleted_by"]) == ("Op", True, "operator")
    assert deleted["removed"]["hosts"] == 3
    assert [h["hostname"] for h in kept.get("/hosts")] == ["untouched"]


def test_history_can_be_erased_too_leaving_only_that_it_happened(api, db_session) -> None:
    kept = Api(api.client)
    kept.host("untouched")
    before = kept.events()
    fill(api, db_session)
    change(api, name="Client name", status="archived")
    erase(api, confirm_name="Client name", erase_history=True)
    [event] = api.events()
    assert event["event_type"] == "operation_deleted"
    assert "Client name" not in str(event) and "10.0.0" not in str(event)
    assert api.client.get(f"{API}/operations/deleted").json()[0]["name"] is None
    assert kept.events() == before
    # The permission to erase ended with that operation.
    with pytest.raises(DBAPIError, match="append-only"), db_session.begin_nested():
        db_session.execute(text("DELETE FROM events"))


# -- the log itself -----------------------------------------------------------


@pytest.mark.parametrize("statement", ["UPDATE events SET event_type = 'x'", "DELETE FROM events"])
def test_the_log_cannot_be_rewritten(api, db_session, statement) -> None:
    with pytest.raises(DBAPIError, match="append-only"), db_session.begin_nested():
        db_session.execute(text(statement))


def test_changes_are_logged_with_what_they_replaced(api) -> None:
    host = api.host("old")
    network = api.network("10.0.0.0/24", label="before")
    interface = api.post("/network-interfaces", host_id=host, ip_address="10.0.0.9")["id"]
    tunnel = api.tunnel(host, None)
    api.patch(f"/hosts/{host}", hostname="new", primary_role="pivot")
    api.patch(f"/networks/{network}", label="after")
    api.patch(f"/network-interfaces/{interface}", network_id=network)
    api.patch(f"/tunnels/{tunnel}", listener_port=4444)
    previous = [(e["entity_type"], e["payload"]["previous"]) for e in api.events() if "previous" in e["payload"]]
    assert previous == [
        ("host", {"hostname": "old", "primary_role": "unknown"}),
        ("network", {"label": "before"}),
        ("interface", {"network_id": None}),
        ("tunnel", {"listener_port": None}),
    ]


def test_every_write_says_which_record_it_is_about(api, db_session) -> None:
    fill(api, db_session)
    assert all(e["entity_id"] and e["entity_type"] and e["actor"] for e in api.events() if e["source"] == "user")
    # Nobody asked for what a scan found; its source is named instead.
    found = api.events("record_discovered")
    assert found and all(e["entity_id"] and e["actor"] is None and e["payload"]["source_name"] for e in found)


def test_a_report_through_the_api_cannot_pose_as_a_tool(api) -> None:
    tunnel = api.tunnel(api.host(), None)
    api.patch(f"/tunnels/{tunnel}/state", 422, state="connected", source="adapter")
    api.patch(f"/tunnels/{tunnel}/state", state="connected")
    assert [e["source"] for e in api.events("tunnel_state_reported")] == ["user"]


def test_events_can_be_read_for_one_record_after_it_is_gone(api) -> None:
    host = api.host("typo")
    api.host("other")
    interface = api.post("/network-interfaces", host_id=host, ip_address="10.0.0.9")["id"]
    delete(api, f"/records/host/{host}")
    kinds = [e["event_type"] for e in api.get("/events", record_id=host)]
    assert kinds == ["record_removed", "interface_added", "host_added"]
    assert [e["event_type"] for e in api.get("/events", record_id=interface)] == ["record_removed", "interface_added"]


# -- removing records ----------------------------------------------------------


def test_a_host_goes_with_its_interfaces_and_the_log_keeps_both(api) -> None:
    host = api.host("typo", primary_role="pivot")
    api.post("/network-interfaces", host_id=host, ip_address="10.0.0.9")
    preview = api.client.get(f"{API}/records/host/{host}/removal").json()
    assert [p["name"] for p in preview["also_removes"]] == ["10.0.0.9"] and preview["blockers"] == []
    delete(api, f"/records/host/{host}")
    assert api.get("/hosts") == api.get("/network-interfaces") == []
    [event] = api.events("record_removed")
    assert event["payload"]["record"]["primary_role"] == "pivot"
    assert event["payload"]["also_removed"][0]["record"]["ip_address"] == "10.0.0.9"
    delete(api, f"/records/host/{host}", 404)


def test_what_others_refer_to_stays_until_they_are_dealt_with(api) -> None:
    a, b = api.host("a"), api.host("b")
    network = api.network("10.0.0.0/24")
    interface = api.post("/network-interfaces", host_id=a, ip_address="10.0.0.9", network_id=network)["id"]
    first, second = api.tunnel(a, b), api.tunnel(b, a)
    link = api.post("/dependencies", dependent_tunnel_id=first, depends_on_tunnel_id=second, dependency_type="routing")
    tool = api.post("/integrations", operation_id=api.operation, host_id=b, **CHISEL)["id"]
    scope = api.post("/discovery/scopes", operation_id=api.operation, cidr="10.0.0.0/30", network_id=network, authorised=True)["id"]

    assert "2 tunnels start or end here" in delete(api, f"/records/host/{a}", 409)["detail"]
    assert "1 connected tool runs on it" in delete(api, f"/records/host/{b}", 409)["detail"]
    assert "1 dependency uses it" in delete(api, f"/records/tunnel/{second}", 409)["detail"]
    detail = delete(api, f"/records/network/{network}", 409)["detail"]
    assert "1 interface is on it" in detail and "authorised for scanning" in detail
    assert len(api.get("/hosts")) == 2 and len(api.get("/tunnels")) == 2 and api.events("record_removed") == []

    for path in (
        f"/dependencies/{link['id']}", f"/records/tunnel/{first}", f"/records/tunnel/{second}",
        f"/integrations/{tool}", f"/discovery/scopes/{scope}", f"/records/interface/{interface}",
        f"/records/network/{network}", f"/records/host/{a}", f"/records/host/{b}",
    ):  # fmt: skip
        delete(api, path)
    assert api.get("/hosts") == api.get("/tunnels") == api.get("/networks") == []


def test_what_a_scan_reported_is_rejected_not_removed(api, db_session) -> None:
    host = scan(api, db_session)
    interface = api.get("/network-interfaces")[0]["id"]
    network = api.get("/networks")[0]["id"]
    api.review("accept", "host", host)
    for path in (f"host/{host}", f"interface/{interface}", f"network/{network}"):
        detail = delete(api, f"/records/{path}", 409)["detail"]
        assert "scan of 10.0.0.0/24 reported" in detail and "Reject it instead" in detail
    assert len(api.get("/observations")) == 3


def test_a_manual_host_a_scan_later_saw_keeps_its_evidence(api, db_session) -> None:
    network = api.network("10.0.0.0/24")
    host = api.host("mine")
    api.post("/network-interfaces", host_id=host, ip_address="10.0.0.5", network_id=network)
    snapshot = Snapshot(
        source=Source(SourceKind.DISCOVERY, "scope:1", "scan"),
        observed_at=datetime.now(timezone.utc),
        hosts=[ObservedHost(key="10.0.0.5", observed_name="10.0.0.5")],
        interfaces=[ObservedInterface(host_key="10.0.0.5", address="10.0.0.5", network_id=network)],
    )
    reconcile(db_session, api.operation, snapshot)
    db_session.commit()
    delete(api, f"/records/host/{host}", 409)


def test_a_dependency_can_be_corrected_and_removed(api) -> None:
    a, b = api.host("a"), api.host("b")
    one, two, three = api.tunnel(a, b), api.tunnel(b, a), api.tunnel(a, b)
    link = api.post("/dependencies", dependent_tunnel_id=one, depends_on_tunnel_id=two, dependency_type="routing")["id"]
    other = api.post("/dependencies", dependent_tunnel_id=one, depends_on_tunnel_id=three, dependency_type="routing")["id"]
    assert api.patch(f"/dependencies/{link}", dependency_type="process")["dependency_type"] == "process"
    api.patch(f"/dependencies/{link}", 422, depends_on_tunnel_id=one)
    api.patch(f"/dependencies/{other}", 409, depends_on_tunnel_id=two, dependency_type="process")
    foreign = Api(api.client)
    elsewhere = foreign.tunnel(foreign.host(), None)
    api.patch(f"/dependencies/{link}", 422, depends_on_tunnel_id=elsewhere)
    api.patch(f"/dependencies/{link}", 422, dependent_tunnel_id=elsewhere)
    [event] = api.events("dependency_updated")
    assert event["payload"]["previous"] == {"dependency_type": "routing"}
    delete(api, f"/dependencies/{link}")
    delete(api, f"/dependencies/{link}", 404)
    assert [d["id"] for d in api.get("/dependencies")] == [other] and len(api.get("/tunnels")) == 3
    [event] = api.events("dependency_removed")
    assert event["payload"]["record"]["dependency_type"] == "process"


def test_merging_keeps_what_the_merged_record_held(api) -> None:
    keep, twin = api.host("a"), api.host("b", primary_role="pivot")
    for host in (keep, twin):
        api.post("/network-interfaces", host_id=host, ip_address="10.0.0.9")
    api.post(f"/hosts/{keep}/merge", duplicate_id=twin)
    payload = api.events("records_merged")[0]["payload"]
    assert payload["merged_record"]["primary_role"] == "pivot" and len(payload["merged_interfaces"]) == 1
