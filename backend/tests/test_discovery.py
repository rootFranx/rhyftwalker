"""Collectors, the scope guard, probing, and discovery jobs.

Nothing here contacts a network beyond this container's own loopback.
"""
import asyncio
import ipaddress
import json
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from app.discovery import collect_local, jobs, probe
from app.discovery.collect_local import CollectionError, parse_linux, parse_windows
from app.discovery.normalise import LocalReport, local_snapshot
from app.discovery.probe import ProbeSettings, probe_scope
from app.discovery.scope import ScopeError, ScopeRules
from app.models.discovery import DiscoveryJob, DiscoveryScope, JobKind, JobStatus
from tests.api import API, Api

LINUX_ADDRESSES = [
    {
        "ifname": "lo", "flags": ["LOOPBACK", "UP"], "link_type": "loopback",
        "address": "00:00:00:00:00:00", "addr_info": [{"local": "127.0.0.1", "prefixlen": 8}],
    },
    {
        "ifname": "eth0", "flags": ["BROADCAST", "UP"], "link_type": "ether",
        "address": "00:1b:21:aa:bb:cc",
        "addr_info": [
            {"local": "10.0.0.5", "prefixlen": 24},
            {"local": "fe80::1", "prefixlen": 64},
        ],
    },
    {"ifname": "ligolo", "flags": [], "link_type": "none", "addr_info": []},
]  # fmt: skip
LINUX_ROUTES = [
    {"dst": "default", "gateway": "10.0.0.1", "dev": "eth0", "metric": 100},
    {"dst": "10.0.0.0/24", "dev": "eth0"},
    {"dst": "10.8.0.0/16", "gateway": "10.0.0.9", "dev": "eth0"},
    {"dst": "10.66.0.0/16", "type": "blackhole"},
]
WINDOWS = {
    "adapters": [{"ifIndex": 7, "MacAddress": "00-1B-21-AA-BB-CC", "Status": "Up"}],
    "addresses": [
        {"ifIndex": 7, "InterfaceAlias": "Ethernet", "IPAddress": "10.0.0.5", "PrefixLength": 24},
        {"ifIndex": 7, "InterfaceAlias": "Ethernet", "IPAddress": "fe80::1%7", "PrefixLength": 64},
        {"ifIndex": 1, "InterfaceAlias": "Loopback", "IPAddress": "127.0.0.1", "PrefixLength": 8},
    ],
    "routes": [
        {"ifIndex": 7, "InterfaceAlias": "Ethernet", "DestinationPrefix": d, "NextHop": hop, "RouteMetric": 0}
        for d, hop in (
            ("0.0.0.0/0", "10.0.0.1"), ("10.0.0.0/24", "0.0.0.0"), ("10.0.0.5/32", "0.0.0.0"),
            ("10.0.0.255/32", "0.0.0.0"), ("224.0.0.0/4", "0.0.0.0"), ("10.8.0.0/16", "10.0.0.9"),
        )
    ],
}  # fmt: skip


def report(interfaces, routes, **extra) -> dict:
    return {
        "format": "rhyftwalker-interfaces/1",
        "collected_at": datetime.now(timezone.utc).isoformat(),
        "machine_id": "m1",
        "hostname": "jump",
        "platform": "Linux",
        "interfaces": interfaces,
        "routes": routes,
        **extra,
    }


@pytest.fixture
def api(db_client) -> Api:
    return Api(db_client)


def scope(api: Api, cidr: str = "10.0.0.0/28", **extra) -> dict:
    return api.post("/discovery/scopes", operation_id=api.operation, cidr=cidr, authorised=True, **extra)


def scan(api: Api, scope_id: str, status: int | None = None, **options) -> dict:
    return api.post(
        "/discovery/jobs", status, kind="remote", operation_id=api.operation, scope_id=scope_id, options=options
    )


@pytest.fixture
def answers(monkeypatch) -> dict:
    """What each address answers, by port. Records every address contacted."""
    state: dict = {"open": {}, "refused": {}, "contacted": []}

    async def fake(address: str, port: int, _timeout: float) -> str:
        state["contacted"].append(address)
        for outcome in ("open", "refused"):
            if port in state[outcome].get(address, ()):
                return outcome
        return "silent"

    monkeypatch.setattr(probe, "connect", fake)
    return state


# --- local interfaces -------------------------------------------------------


@pytest.mark.parametrize(
    "parsed",
    [parse_linux(LINUX_ADDRESSES, LINUX_ROUTES), parse_windows(WINDOWS)],
    ids=["linux", "windows"],
)
def test_both_platforms_normalise_to_the_same_facts(parsed) -> None:
    snapshot = local_snapshot(LocalReport.model_validate(report(*parsed)))
    [interface] = snapshot.interfaces
    assert (interface.address, interface.cidr) == ("10.0.0.5", "10.0.0.0/24")
    assert interface.mac == "00:1b:21:aa:bb:cc"
    routes = {(r.destination, r.gateway) for r in snapshot.routes}
    assert routes == {
        ("0.0.0.0/0", "10.0.0.1"),
        ("10.0.0.0/24", None),
        ("10.8.0.0/16", "10.0.0.9"),
    }
    assert snapshot.warnings == []


def test_the_collector_runs_on_its_own() -> None:
    """It is handed to people to run on other machines, so it may import nothing of ours."""
    done = subprocess.run(
        [sys.executable, "-I", collect_local.__file__], capture_output=True, text=True, check=True, cwd="/"
    )
    collected = LocalReport.model_validate(json.loads(done.stdout))
    assert collected.platform == "Linux"
    assert "127.0.0.1/8" in {a for i in collected.interfaces for a in i.addresses}


def test_a_missing_tool_is_explained(monkeypatch) -> None:
    def missing(*_args, **_options):
        raise FileNotFoundError

    monkeypatch.setattr(collect_local.subprocess, "run", missing)
    with pytest.raises(CollectionError, match="ip is not installed"):
        collect_local.collect()


def test_unreadable_values_are_reported_not_fatal() -> None:
    parsed = LocalReport.model_validate(
        report([{"name": "eth0", "addresses": ["nonsense", "10.0.0.5/24"]}], [{"destination": "?"}])
    )
    snapshot = local_snapshot(parsed)
    assert len(snapshot.interfaces) == 1
    assert len(snapshot.warnings) == 2


def test_local_job_records_this_machine_only(api, monkeypatch) -> None:
    interfaces, routes = parse_linux(LINUX_ADDRESSES, LINUX_ROUTES)
    monkeypatch.setattr(jobs, "collect", lambda: report(interfaces, routes))
    operator = api.host("kali", primary_role="operator")
    body = {"kind": "local", "operation_id": api.operation, "host_id": operator}
    first = api.post("/discovery/jobs", **body)
    assert first["status"] == "completed", first["error"]
    again = api.post("/discovery/jobs", **body)
    assert (again["result"]["created"], again["result"]["updated"]) == (0, 0)
    [host] = api.get("/hosts")
    assert (host["id"], host["hostname"]) == (operator, "kali")
    assert [i["ip_address"] for i in api.get("/network-interfaces")] == ["10.0.0.5"]
    assert {n["cidr"] for n in api.get("/networks")} == {"10.0.0.0/24", "10.8.0.0/16"}
    assert len(api.get("/routing-entries")) == 3


def test_a_failed_collection_is_recorded(api, monkeypatch) -> None:
    def broken():
        raise CollectionError("ip is not installed on this machine")

    monkeypatch.setattr(jobs, "collect", broken)
    job = api.post("/discovery/jobs", kind="local", operation_id=api.operation)
    assert (job["status"], job["error"]) == ("failed", "ip is not installed on this machine")
    [event] = api.events("discovery_failed")
    assert event["payload"]["error"] == job["error"]


def test_an_unexpected_failure_is_recorded_without_leaking_detail(api, monkeypatch) -> None:
    def broken():
        raise RuntimeError("secret detail")

    monkeypatch.setattr(jobs, "collect", broken)
    job = api.post("/discovery/jobs", kind="local", operation_id=api.operation)
    assert job["status"] == "failed"
    assert "secret" not in job["error"]


# --- imports ----------------------------------------------------------------


def test_importing_a_report_from_another_machine(api) -> None:
    body = report(*parse_linux(LINUX_ADDRESSES, LINUX_ROUTES))
    job = api.post("/discovery/imports", operation_id=api.operation, report=body)
    assert (job["kind"], job["status"], job["total"]) == ("import", "completed", 1)
    [host] = api.get("/hosts")
    assert (host["hostname"], host["review_status"]) == ("jump", "discovered")
    again = api.post("/discovery/imports", operation_id=api.operation, report=body)
    assert again["result"]["created"] == 0


def test_an_import_cannot_claim_to_be_from_the_future(api) -> None:
    ahead = (datetime.now(timezone.utc) + timedelta(days=30)).isoformat()
    body = report([{"name": "e", "addresses": ["10.0.0.5/24"]}], [], collected_at=ahead)
    api.post("/discovery/imports", operation_id=api.operation, report=body)
    seen = datetime.fromisoformat(api.get("/hosts")[0]["last_observed_at"])
    assert seen <= datetime.now(timezone.utc)


def test_a_file_of_another_kind_is_refused(api) -> None:
    api.post("/discovery/imports", 422, operation_id=api.operation, report={"format": "other"})


def test_the_collector_can_be_downloaded(db_client) -> None:
    response = db_client.get(f"{API}/discovery/collector")
    assert response.text == Path(collect_local.__file__).read_text("utf-8")
    assert "collect_local.py" in response.headers["content-disposition"]


# --- scope ------------------------------------------------------------------


@pytest.mark.parametrize(
    ("cidr", "exclusions", "message"),
    [
        ("10.0.0.0/8", [], "at most"),
        ("10.0.0.5/24", [], "host bits"),
        ("127.0.0.0/28", [], "loopback"),
        ("0.0.0.0/0", [], "at most"),
        ("::/120", [], "loopback"),
        ("10.0.0.0/24", ["10.0.1.0/28"], "outside"),
        ("web.example", [], "does not appear"),
    ],
)
def test_unsafe_scopes_are_refused(cidr, exclusions, message) -> None:
    with pytest.raises(ScopeError, match=message):
        ScopeRules.parse(cidr, exclusions)


def test_exclusions_are_never_offered() -> None:
    rules = ScopeRules.parse("10.0.0.0/29", ["10.0.0.4/31", "10.0.0.1"])
    assert [str(a) for a in rules.addresses()] == ["10.0.0.2", "10.0.0.3", "10.0.0.6"]


def test_a_scope_needs_a_statement_of_authorisation(api) -> None:
    body = {"operation_id": api.operation, "cidr": "10.0.0.0/28"}
    api.post("/discovery/scopes", 422, **body)
    api.post("/discovery/scopes", 422, **body, authorised=False)
    assert api.get("/discovery/scopes") == []


def test_a_scope_creates_or_uses_a_network(api) -> None:
    created = scope(api, label="lab")
    [network] = api.get("/networks")
    assert (network["id"], network["is_target_scope"]) == (created["network_id"], True)
    scope(api, "10.0.0.8/29", network_id=network["id"])
    assert len(api.get("/networks")) == 1
    outside = {"operation_id": api.operation, "authorised": True, "network_id": network["id"]}
    api.post("/discovery/scopes", 422, cidr="10.0.1.0/29", **outside)


# --- probing ----------------------------------------------------------------


def _probe(rules: ScopeRules, *targets: str, **settings) -> probe.ProbeReport:
    addresses = [ipaddress.ip_address(t) for t in targets] or None
    return asyncio.run(probe_scope(rules, ProbeSettings(**settings), targets=addresses))


def _loopback(prefix: int = 29) -> ScopeRules:
    # Built directly: ScopeRules.parse refuses loopback, which is all a test may contact.
    return ScopeRules(ipaddress.ip_network(f"127.0.0.0/{prefix}"))


def test_real_connections_tell_open_refused_and_silent_apart() -> None:
    async def run() -> tuple[str, str, str]:
        server = await asyncio.start_server(lambda _r, w: w.close(), "127.0.0.1", 0)
        port = server.sockets[0].getsockname()[1]
        opened = await probe.connect("127.0.0.1", port, 1)
        server.close()
        await server.wait_closed()
        refused = await probe.connect("127.0.0.1", port, 1)

        async def never(*_args):
            await asyncio.sleep(10)

        original, asyncio.open_connection = asyncio.open_connection, never
        try:
            silent = await probe.connect("127.0.0.1", port, 0.05)
        finally:
            asyncio.open_connection = original
        return opened, refused, silent

    assert asyncio.run(run()) == ("open", "refused", "silent")


def test_an_address_outside_the_scope_is_never_contacted(answers) -> None:
    with pytest.raises(ExceptionGroup) as caught:
        _probe(ScopeRules.parse("10.0.0.0/29", ["10.0.0.3"]), "10.0.0.3")
    assert caught.group_contains(PermissionError, match="outside the authorised scope")
    assert answers["contacted"] == []


def test_identical_answers_from_everywhere_are_not_hosts(answers) -> None:
    rules = ScopeRules.parse("10.0.0.0/27", [])
    everyone = [str(a) for a in rules.addresses()]
    answers["refused"] = {a: (22, 80) for a in everyone}
    answers["open"] = {everyone[4]: (22,)}
    report_ = _probe(rules, ports=(22, 80), connections_per_second=500)
    assert [r.address for r in report_.results] == [everyone[4]]
    assert "29 of 30 addresses gave the identical answer" in report_.warnings[0]


def test_connections_are_paced(answers) -> None:
    started = datetime.now()
    _probe(ScopeRules.parse("10.0.0.0/28", []), ports=(22,), connections_per_second=50)
    assert (datetime.now() - started).total_seconds() >= 13 / 50


def test_stopping_keeps_what_was_found(answers) -> None:
    answers["open"] = {"10.0.0.1": (22,)}
    done: list[int] = []
    report_ = asyncio.run(
        probe_scope(
            ScopeRules.parse("10.0.0.0/24", []),
            ProbeSettings(ports=(22,), concurrency=1, connections_per_second=500),
            on_progress=done.append,
            should_stop=lambda: len(done) >= 3,
        )
    )
    assert report_.stopped
    assert report_.probed == {"10.0.0.1", "10.0.0.2", "10.0.0.3"}
    assert [r.address for r in report_.results] == ["10.0.0.1"]


def test_stopping_does_not_wait_out_a_slow_rate(answers) -> None:
    started = datetime.now()
    report_ = asyncio.run(
        probe_scope(
            ScopeRules.parse("10.0.0.0/24", []),
            ProbeSettings(ports=(22,), concurrency=32, connections_per_second=1),
            should_stop=lambda: datetime.now() - started > timedelta(seconds=0.3),
        )
    )
    assert report_.stopped
    assert datetime.now() - started < timedelta(seconds=2)


# --- remote jobs ------------------------------------------------------------


def test_a_scan_records_hosts_with_their_evidence_and_no_guesses(api, answers) -> None:
    answers["open"] = {"10.0.0.3": (22, 445)}
    answers["refused"] = {"10.0.0.9": (22,)}
    created = scope(api, exclusions=["10.0.0.14"])
    job = scan(api, created["id"], ports=[445, 22, 22], connections_per_second=500)
    assert (job["status"], job["error"]) == ("completed", None)
    assert (job["total"], job["completed"], job["result"]["answered"]) == (13, 13, 2)
    assert "10.0.0.14" not in answers["contacted"]
    hosts = {h["observed_name"]: h for h in api.get("/hosts")}
    assert set(hosts) == {"10.0.0.3", "10.0.0.9"}
    host = hosts["10.0.0.3"]
    assert (host["hostname"], host["primary_role"], host["review_status"]) == (None, "unknown", "discovered")
    details = api.get("/observations", entity_id=host["id"])[0]["data"]["details"]
    assert details == {"collection": "remote discovery", "open_ports": [22, 445], "refused_ports": []}
    assert {i["network_id"] for i in api.get("/network-interfaces")} == {created["network_id"]}


def test_scanning_again_updates_instead_of_duplicating(api, answers) -> None:
    answers["open"] = {"10.0.0.3": (22,), "10.0.0.4": (22,)}
    created = scope(api)
    scan(api, created["id"], ports=[22], connections_per_second=500)
    del answers["open"]["10.0.0.4"]
    again = scan(api, created["id"], ports=[22], connections_per_second=500)
    assert (again["result"]["created"], again["result"]["missing"]) == (0, 2)
    assert {h["observed_name"]: h["is_stale"] for h in api.get("/hosts")} == {
        "10.0.0.3": False,
        "10.0.0.4": True,
    }


def test_the_same_range_scanned_in_two_places_stays_apart(api, answers) -> None:
    answers["open"] = {"10.0.0.3": (22,)}
    for label in ("behind a", "behind b"):
        scan(api, scope(api, label=label)["id"], ports=[22], connections_per_second=500)
    assert len(api.get("/hosts")) == len(api.get("/networks")) == 2


def test_a_scope_that_is_off_cannot_be_scanned(api, answers) -> None:
    created = scope(api)
    api.patch(f"/discovery/scopes/{created['id']}", enabled=False)
    scan(api, created["id"], 422)
    assert answers["contacted"] == []
    api.patch(f"/discovery/scopes/{created['id']}", enabled=True)
    assert api.client.delete(f"{API}/discovery/scopes/{created['id']}").status_code == 204
    scan(api, created["id"], 404)
    assert [e["event_type"] for e in api.events("scope_added", "scope_updated", "scope_removed")] == [
        "scope_added",
        "scope_updated",
        "scope_updated",
        "scope_removed",
    ]


def test_withdrawing_a_scope_ends_its_scan_and_records_nothing(
    api, db_session, session_factory, monkeypatch
) -> None:
    created = scope(api, "10.0.0.0/24")
    monkeypatch.setattr(jobs, "_CHECK_SECONDS", 0.01)

    async def answer_and_withdraw(_address: str, _port: int, _timeout: float) -> str:
        with session_factory() as session:
            session.get(DiscoveryScope, created["id"]).enabled = False
            session.commit()
        await asyncio.sleep(0.05)
        return "open"

    monkeypatch.setattr(probe, "connect", answer_and_withdraw)
    job = scan(api, created["id"], ports=[22], concurrency=1)
    assert job["status"] == "stopped"
    assert job["completed"] < 20
    assert "Nothing was recorded" in job["error"]
    assert api.get("/hosts") == []


def test_limits_on_scan_settings(api) -> None:
    created = scope(api)
    for options in ({"concurrency": 1000}, {"ports": []}, {"ports": [0]}, {"connections_per_second": 10**6}):
        scan(api, created["id"], 422, **options)


def test_only_one_job_at_a_time_and_it_can_be_stopped(api, db_session, session_factory) -> None:
    job = DiscoveryJob(operation_id=api.operation, kind=JobKind.LOCAL, status=JobStatus.RUNNING, settings={})
    db_session.add(job)
    db_session.commit()
    api.post("/discovery/jobs", 409, kind="local", operation_id=api.operation)
    assert api.post(f"/discovery/jobs/{job.id}/stop")["stop_requested"] is True
    assert jobs.fail_interrupted_jobs(session_factory) == 1
    db_session.refresh(job)
    assert (job.status, job.error) == (JobStatus.FAILED, "The backend restarted while this was running.")
    api.post(f"/discovery/jobs/{job.id}/stop", 409)
