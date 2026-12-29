"""Ligolo-ng and Chisel adapters against mocked tools, and the polling around them.

The sample answers follow the source of Ligolo-ng v0.9.3 (LigoloAgent.MarshalJSON
and daemon.go) and Chisel v1.13.1 (server_handler.go and remote.go).
"""
import json
import uuid

import httpx
import pytest

from app.integrations import ligolo, service
from app.integrations.chisel import parse_log, read_tail
from tests.api import API, Api


def agent(session: str = "aabbcc", running: bool = True, name: str = "root@pivot", **extra) -> dict:
    return {
        "Name": name,
        "SessionID": session,
        "RemoteAddr": "203.0.113.7:50000",
        "Interface": "ligolo" if running else "",
        "Running": running,
        "Network": [
            {"Index": 1, "Name": "lo", "HardwareAddr": "", "Addresses": ["127.0.0.1/8", "::1/128"]},
            {"Index": 2, "Name": "eth0", "HardwareAddr": "00:1b:21:aa:bb:cc", "Addresses": ["10.0.0.5/24", "fe80::1/64"]},
        ],
        "Listeners": [],
        **extra,
    }  # fmt: skip


def listener(online: bool | None = True, session: str = "aabbcc") -> dict:
    return {
        "ListenerID": 0, "Agent": "root@pivot", "SessionID": session, "Network": "tcp",
        "ListenerAddr": "0.0.0.0:4444", "RedirectAddr": "127.0.0.1:80", "Online": online,
    }  # fmt: skip


class FakeLigolo:
    def __init__(self) -> None:
        self.agents = {"1": agent()}
        self.interfaces: object = {
            "ligolo": {"Active": True, "Routes": [{"Destination": "10.0.0.0/24", "Active": True}]},
            "planned": {"Active": False, "Routes": [{"Destination": "10.77.0.0/24", "Active": False}]},
        }
        self.listeners: object = None
        self.down = False
        self.sign_ins = 0
        self.token = "t1"

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if self.down:
            raise httpx.ConnectError("connection refused", request=request)
        if request.url.path == "/api/auth":
            self.sign_ins += 1
            if json.loads(request.content) != {"Username": "ligolo", "Password": "hunter2"}:
                return httpx.Response(500, json={"error": "invalid credentials"})
            return httpx.Response(200, json={"token": self.token})
        if request.headers.get("Authorization") != self.token:
            return httpx.Response(401, json={"error": "invalid token"})
        name = request.url.path.removeprefix("/api/v1/")
        # Not json=, which sends an empty body for None where Go sends null.
        return httpx.Response(200, text=json.dumps(getattr(self, name)))


CHISEL_START = """2026/12/29 10:00:00 server: Reverse tunnelling enabled
2026/12/29 10:00:00 server: Fingerprint abc=
2026/12/29 10:00:00 server: Listening on http://0.0.0.0:8080
"""


def opened(number: int, remotes: str, address: str = "198.51.100.4:41000", user: str = "-") -> str:
    return f"2026/12/29 10:01:00 server: session#{number}: Open (user={user} addr={address} remotes={remotes})\n"


def closed(number: int) -> str:
    return f"2026/12/29 10:02:00 server: session#{number}: Close (user=- addr=198.51.100.4:41000 duration=1m0s)\n"


class FakeChisel:
    def __init__(self) -> None:
        self.version = "1.13.1"
        self.health = "OK\n"
        self.down = False

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if self.down:
            raise httpx.ConnectTimeout("timed out", request=request)
        return httpx.Response(200, text=self.health if request.url.path == "/health" else self.version)


class Lab:
    """One configured integration whose tool is a fake."""

    def __init__(self, api: Api, tool, kind: str, config: dict, poll) -> None:
        self.api, self.tool = api, tool
        self.home = api.host("proxy", primary_role="operator")
        self.id = api.post(
            "/integrations", operation_id=api.operation, kind=kind, name=f"my {kind}",
            host_id=self.home, config={"url": "http://tool.test:8080", **config},
        )["id"]  # fmt: skip
        self._poll = poll

    def poll(self, times: int = 1) -> dict:
        for _ in range(times):
            self._poll(uuid.UUID(self.id), httpx.MockTransport(self.tool))
        return self.read()

    def read(self) -> dict:
        return next(i for i in self.api.get("/integrations") if i["id"] == self.id)

    def states(self) -> dict:
        return {t["tunnel_type"]: t["state"] for t in self.api.get("/tunnels")}

    def hosts(self) -> dict:
        return {h["hostname"] or h["observed_name"]: h for h in self.api.get("/hosts")}


@pytest.fixture
def api(db_client) -> Api:
    return Api(db_client)


@pytest.fixture
def poll(db_session, session_factory, integration_files):
    def run(integration_id: uuid.UUID, transport: httpx.BaseTransport) -> None:
        db_session.commit()
        service.poll(session_factory, integration_id, integration_files, transport)
        db_session.expire_all()

    ligolo._tokens.clear()
    return run


@pytest.fixture
def ligolo_lab(api, poll, integration_files) -> Lab:
    (integration_files / "ligolo-password").write_text("hunter2\n")
    config = {"username": "ligolo", "password_file": "ligolo-password"}
    return Lab(api, FakeLigolo(), "ligolo", config, poll)


@pytest.fixture
def chisel_log(integration_files):
    path = integration_files / "chisel.log"
    path.write_text(CHISEL_START)
    return path


@pytest.fixture
def chisel_lab(api, poll, chisel_log) -> Lab:
    return Lab(api, FakeChisel(), "chisel", {"log_file": "chisel.log"}, poll)


# --- ligolo-ng --------------------------------------------------------------


def test_ligolo_agent_becomes_a_pivot_with_its_interfaces_and_tunnel(ligolo_lab) -> None:
    status = ligolo_lab.poll()
    assert (status["status"], status["last_error"]) == ("online", None)
    pivot = ligolo_lab.hosts()["pivot"]
    assert (pivot["primary_role"], pivot["review_status"]) == ("pivot", "discovered")
    [interface] = ligolo_lab.api.get("/network-interfaces")
    assert (interface["ip_address"], interface["mac_address"]) == ("10.0.0.5", "00:1b:21:aa:bb:cc")
    [tunnel] = ligolo_lab.api.get("/tunnels")
    assert (tunnel["source_host_id"], tunnel["target_host_id"]) == (ligolo_lab.home, pivot["id"])
    assert (tunnel["technology"], tunnel["state"]) == ("ligolo", "connected")
    # Only the active route, and it leads to the network the agent is on.
    [route] = ligolo_lab.api.get("/routing-entries")
    assert (route["destination"], route["interface_name"]) == ("10.0.0.0/24", "ligolo")
    assert (route["network_id"], route["tunnel_id"]) == (interface["network_id"], tunnel["id"])


def test_ligolo_polling_again_changes_nothing(ligolo_lab) -> None:
    ligolo_lab.poll()
    before = len(ligolo_lab.api.events())
    ligolo_lab.poll(3)
    assert len(ligolo_lab.api.events()) == before
    assert ligolo_lab.tool.sign_ins == 1


def test_ligolo_configuration_alone_is_not_a_connection(ligolo_lab) -> None:
    ligolo_lab.tool.agents = {}
    ligolo_lab.poll()
    assert ligolo_lab.api.get("/tunnels") == []
    # The planned route exists only in a file. The active one is in the kernel.
    [route] = ligolo_lab.api.get("/routing-entries")
    assert (route["destination"], route["tunnel_id"]) == ("10.0.0.0/24", None)


def test_ligolo_idle_agent_is_only_reachable_when_ligolo_says_it_is_there(ligolo_lab) -> None:
    ligolo_lab.tool.agents = {"1": agent(running=False)}
    ligolo_lab.poll()
    assert ligolo_lab.states() == {"other": "disconnected"}
    assert ligolo_lab.hosts()["pivot"]["primary_role"] == "unknown"
    ligolo_lab.tool.listeners = [listener(online=True)]
    ligolo_lab.poll()
    assert ligolo_lab.states() == {"other": "reachable", "reverse_tunnel": "connected"}


def test_ligolo_tunnel_transitions(ligolo_lab) -> None:
    ligolo_lab.tool.listeners = [listener()]
    ligolo_lab.poll()
    assert ligolo_lab.states() == {"other": "connected", "reverse_tunnel": "connected"}
    ligolo_lab.tool.agents = {"1": agent(running=False)}
    ligolo_lab.tool.listeners = [listener(online=False)]
    ligolo_lab.poll()
    assert ligolo_lab.states() == {"other": "disconnected", "reverse_tunnel": "disconnected"}
    # Same machine, new connection: same records.
    ligolo_lab.tool.agents = {"9": agent(RemoteAddr="203.0.113.99:1")}
    ligolo_lab.tool.listeners = [listener()]
    ligolo_lab.poll()
    assert ligolo_lab.states() == {"other": "connected", "reverse_tunnel": "connected"}
    assert len(ligolo_lab.api.get("/hosts")) == 2


def test_ligolo_with_missing_metadata(ligolo_lab) -> None:
    ligolo_lab.tool.agents = {"1": {"Name": "odd", "SessionID": "s", "Running": True, "Network": None}}
    ligolo_lab.tool.interfaces = {"tun0": {"Active": True, "Routes": None}}
    ligolo_lab.tool.listeners = [listener(online=None, session="s")]
    assert ligolo_lab.poll()["status"] == "online"
    odd = ligolo_lab.hosts()["odd"]
    assert odd["hostname"] is None
    assert ligolo_lab.states() == {"other": "connected", "reverse_tunnel": "unknown"}


def test_ligolo_signs_in_again_when_the_token_expires(ligolo_lab) -> None:
    ligolo_lab.poll()
    ligolo_lab.tool.token = "t2"
    assert ligolo_lab.poll()["status"] == "online"
    assert ligolo_lab.tool.sign_ins == 2


def test_ligolo_changed_password_file_is_tried_at_once(ligolo_lab, integration_files) -> None:
    """The real proxy's old token stayed valid and hid a wrong new setting."""
    assert ligolo_lab.poll()["status"] == "online"
    (integration_files / "other").write_text("not it")
    for name, message in (("other", "refused the user name or password"), ("gone", "no file")):
        config = {"url": "http://tool.test:8080", "username": "ligolo", "password_file": name}
        ligolo_lab.api.patch(f"/integrations/{ligolo_lab.id}", config=config)
        assert message in ligolo_lab.poll()["last_error"]


def test_ligolo_wrong_password_is_explained_and_never_echoed(ligolo_lab, integration_files) -> None:
    (integration_files / "ligolo-password").write_text("wrong-password")
    status = ligolo_lab.poll()
    assert status["last_error"] == "Ligolo-ng refused the user name or password"
    everything = json.dumps([status, ligolo_lab.api.events()])
    assert "wrong-password" not in everything


@pytest.mark.parametrize("answer", [{"1": {"Name": "x"}}, [], "text"])
def test_ligolo_unknown_answers_are_an_error_not_an_empty_list(ligolo_lab, answer) -> None:
    ligolo_lab.poll()
    ligolo_lab.tool.agents = answer
    assert "not in a known form" in ligolo_lab.poll()["last_error"]
    assert ligolo_lab.states() == {"other": "connected"}


#: What a real v0.9.3 proxy and agent answered in an isolated lab.
RECORDED_AGENTS = """{"1": {
  "Name": "root@edge-agent",
  "Network": [
    {"Index": 1, "MTU": 65536, "Name": "lo", "HardwareAddr": "", "Flags": 37,
     "Addresses": ["127.0.0.1/8", "::1/128"]},
    {"Index": 2, "MTU": 1500, "Name": "eth0", "HardwareAddr": "b2:b8:99:ec:4c:7b", "Flags": 51,
     "Addresses": ["10.222.30.2/24"]},
    {"Index": 3, "MTU": 1500, "Name": "eth1", "HardwareAddr": "e6:d9:1e:70:a2:9c", "Flags": 51,
     "Addresses": ["10.222.20.3/24"]}],
  "SessionID": "b2b899ec4c7b", "RemoteAddr": "10.222.20.3:46208",
  "Interface": "", "Running": false, "Listeners": null}}"""
RECORDED_INTERFACES = """{"lab0": {"Routes": [
  {"Destination": "10.222.30.0/24", "Active": true},
  {"Destination": "fe80::/64", "Active": true}], "Active": true}}"""
RECORDED_LISTENERS = """[{"ListenerID": 0, "AgentID": 1, "Agent": "root@edge-agent",
  "RemoteAddr": "10.222.20.3:46208", "SessionID": "b2b899ec4c7b", "Network": "tcp",
  "ListenerAddr": "0.0.0.0:4444", "RedirectAddr": "127.0.0.1:8080", "Online": true}]"""


def test_ligolo_routes_reach_the_hosts_behind_its_agent(ligolo_lab) -> None:
    ligolo_lab.poll()
    api = ligolo_lab.api
    [network] = api.get("/networks")
    server = api.host("files")
    api.post("/network-interfaces", host_id=server, network_id=network["id"], ip_address="10.0.0.9")
    found = outcome(api, ligolo_lab.home, f"host:{server}")
    assert (found["outcome"], found["routes"][0]["carries"]) == ("reachable", "Any traffic")
    # Ligolo said so a moment ago. The operator typed in the address.
    steps = found["routes"][0]["steps"]
    assert steps[0]["evidence"][0]["basis"] == "verified"
    assert (steps[-1]["basis"], found["routes"][0]["basis"]) == ("configured", "configured")
    ligolo_lab.tool.agents["1"]["Running"] = False
    ligolo_lab.poll()
    assert outcome(api, ligolo_lab.home, f"host:{server}")["outcome"] in ("uncertain", "unreachable")


def test_ligolo_answers_recorded_from_a_real_proxy(ligolo_lab) -> None:
    tool = ligolo_lab.tool
    # Just joined: nothing started, no TUN interface, no listener.
    tool.agents, tool.interfaces, tool.listeners = json.loads(RECORDED_AGENTS), {}, None
    status = ligolo_lab.poll()
    assert (status["status"], status["warnings"]) == ("online", [])
    assert ligolo_lab.states() == {"other": "disconnected"}
    assert ligolo_lab.hosts()["edge-agent"]["primary_role"] == "unknown"
    assert {n["cidr"] for n in ligolo_lab.api.get("/networks")} == {"10.222.20.0/24", "10.222.30.0/24"}

    tool.agents["1"].update(Running=True, Interface="lab0")
    tool.interfaces, tool.listeners = json.loads(RECORDED_INTERFACES), json.loads(RECORDED_LISTENERS)
    ligolo_lab.poll()
    assert ligolo_lab.states() == {"other": "connected", "reverse_tunnel": "connected"}
    assert ligolo_lab.hosts()["edge-agent"]["primary_role"] == "pivot"
    # The TUN device's own link-local route leads nowhere worth recording.
    assert [r["destination"] for r in ligolo_lab.api.get("/routing-entries")] == ["10.222.30.0/24"]

    # Stopped by the operator: Ligolo keeps naming the interface.
    tool.agents["1"]["Running"] = False
    ligolo_lab.poll()
    assert ligolo_lab.states() == {"other": "reachable", "reverse_tunnel": "connected"}


# --- losing and regaining a tool --------------------------------------------


def test_a_lost_tool_makes_its_tunnels_unknown_then_recovers(ligolo_lab) -> None:
    ligolo_lab.poll()
    ligolo_lab.tool.down = True
    first = ligolo_lab.poll()
    assert (first["status"], ligolo_lab.states()) == ("failing", {"other": "connected"})
    assert "Cannot reach http://tool.test:8080" in first["last_error"]
    third = ligolo_lab.poll(2)
    assert (third["status"], ligolo_lab.states()) == ("offline", {"other": "unknown"})
    ligolo_lab.poll(4)
    ligolo_lab.tool.down = False
    assert ligolo_lab.poll()["status"] == "online"
    assert ligolo_lab.states() == {"other": "connected"}
    logged = [e["event_type"] for e in ligolo_lab.api.events() if e["event_type"].startswith("integration_")]
    assert logged == [
        "integration_added", "integration_online", "integration_failed",
        "integration_offline", "integration_online",
    ]  # fmt: skip


def test_a_crashing_adapter_is_contained(ligolo_lab, monkeypatch) -> None:
    def crash(*_args):
        raise RuntimeError("internal detail")

    monkeypatch.setitem(service.ADAPTERS, service.IntegrationKind.LIGOLO, crash)
    status = ligolo_lab.poll()
    assert status["status"] == "failing"
    assert "internal detail" not in status["last_error"]


def test_a_manual_report_still_works_beside_an_integration(ligolo_lab) -> None:
    api = ligolo_lab.api
    other = api.host("elsewhere")
    manual = api.tunnel(ligolo_lab.home, other)
    api.patch(f"/tunnels/{manual}/state", state="connected")
    ligolo_lab.poll()
    ligolo_lab.tool.down = True
    ligolo_lab.poll(3)
    assert api.one("/tunnels", manual)["state"] == "connected"


def test_an_operator_report_after_the_tool_was_lost_stands(ligolo_lab) -> None:
    ligolo_lab.poll()
    ligolo_lab.tool.down = True
    ligolo_lab.poll(3)
    [tunnel] = ligolo_lab.api.get("/tunnels")
    ligolo_lab.api.patch(f"/tunnels/{tunnel['id']}/state", state="disconnected")
    ligolo_lab.poll(3)
    assert ligolo_lab.states() == {"other": "disconnected"}


def test_switching_off_and_removing(ligolo_lab) -> None:
    ligolo_lab.poll()
    off = ligolo_lab.api.patch(f"/integrations/{ligolo_lab.id}", enabled=False)
    assert (off["status"], ligolo_lab.states()) == ("disabled", {"other": "unknown"})
    assert ligolo_lab.poll()["status"] == "disabled"
    ligolo_lab.api.post(f"/integrations/{ligolo_lab.id}/check", 409)
    assert ligolo_lab.api.client.delete(f"{API}/integrations/{ligolo_lab.id}").status_code == 204
    # What it reported stays, no longer vouched for.
    assert ligolo_lab.hosts()["pivot"]["is_stale"] is True
    assert ligolo_lab.hosts()["proxy"]["is_stale"] is True


def test_editing_while_a_poll_is_running_discards_the_old_answer(ligolo_lab) -> None:
    original = ligolo_lab.tool

    def edit_then_answer(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/agents"):
            config = {**ligolo_lab.read()["config"], "url": "http://other.test"}
            ligolo_lab.api.patch(f"/integrations/{ligolo_lab.id}", config=config)
        return original(request)

    ligolo_lab.tool = edit_then_answer
    assert ligolo_lab.poll()["status"] == "pending"
    assert ligolo_lab.api.get("/tunnels") == []


# --- chisel -----------------------------------------------------------------


def test_chisel_log_reading() -> None:
    log = CHISEL_START + opened(1, "R:127.0.0.1:1080:socks") + opened(2, "-", user="bob") + closed(1)
    [session] = parse_log(log.splitlines()).sessions
    assert (session.number, session.client, session.remotes) == (2, "bob@198.51.100.4", ())
    # Only the last run of the server counts: a killed one never logs a close.
    assert parse_log((log + CHISEL_START).splitlines()).sessions == []
    prefixed = "chisel-1  | " + opened(3, "3000:example:80").strip()
    assert len(parse_log([prefixed, "noise", ""]).sessions) == 1


def test_chisel_reads_only_the_end_of_a_huge_log(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr("app.integrations.chisel.MAX_LOG_BYTES", 40)
    (tmp_path / "log").write_text("a" * 100 + "\nlast line\n")
    assert read_tail(tmp_path / "log") == (["last line"], True)


def test_chisel_remotes_become_directed_tunnels(chisel_lab, chisel_log) -> None:
    remotes = "R:0.0.0.0:1080:127.0.0.1:socks,R:0.0.0.0:2222:10.0.0.9:22,0.0.0.0:5353:1.1.1.1:53/udp"
    remotes = remotes.replace("127.0.0.1:socks", "socks")
    chisel_log.write_text(CHISEL_START + opened(1, remotes))
    status = chisel_lab.poll()
    assert (status["status"], status["tool_version"], status["warnings"]) == ("online", "1.13.1", [])
    client = chisel_lab.hosts()["Chisel client 198.51.100.4"]
    assert (client["hostname"], client["primary_role"]) == (None, "pivot")
    tunnels = {t["listener_port"]: t for t in chisel_lab.api.get("/tunnels")}
    assert {port: t["tunnel_type"] for port, t in tunnels.items()} == {
        1080: "socks", 2222: "reverse_tunnel", 5353: "port_forward",
    }  # fmt: skip
    assert {t["state"] for t in tunnels.values()} == {"connected"}
    assert tunnels[1080]["source_host_id"] == chisel_lab.home
    assert tunnels[5353]["target_host_id"] == chisel_lab.home
    assert tunnels[5353]["listener_protocol"] == "udp"
    # The address may be a NAT gateway, so it is not claimed as an interface.
    assert chisel_lab.api.get("/network-interfaces") == []
    # Where each listens and leads. A proxy leads wherever it is asked to.
    assert (tunnels[2222]["listener_address"], tunnels[2222]["forwards_to"]) == ("0.0.0.0", "10.0.0.9:22")
    assert (tunnels[1080]["forwards_to"], tunnels[5353]["forwards_to"]) == (None, "1.1.1.1:53/udp")


def outcome(api: Api, source: str, destination: str, **options) -> dict:
    [found] = api.get("/routes/trace", source=f"host:{source}", destination=destination, **options)["interpretations"]
    return found


def test_a_chisel_forward_reaches_one_port_behind_its_client(chisel_lab, chisel_log) -> None:
    chisel_log.write_text(CHISEL_START + opened(1, "R:127.0.0.1:2222:10.0.0.9:22"))
    chisel_lab.poll()
    api = chisel_lab.api
    network = api.network("10.0.0.0/24")
    client = chisel_lab.hosts()["Chisel client 198.51.100.4"]["id"]
    api.post("/network-interfaces", host_id=client, network_id=network, ip_address="10.0.0.5")
    server = api.host("files")
    api.post("/network-interfaces", host_id=server, network_id=network, ip_address="10.0.0.9")
    found = outcome(api, chisel_lab.home, f"host:{server}")
    assert (found["outcome"], found["routes"][0]["port"]) == ("port_only", "tcp/22")
    assert outcome(api, chisel_lab.home, f"network:{network}")["outcome"] == "unreachable"


def test_chisel_transitions_and_reconnection(chisel_lab, chisel_log) -> None:
    first = opened(1, "R:0.0.0.0:1080:socks")
    for log, state in (
        (first, "connected"),
        (first + closed(1), "disconnected"),
        (first + closed(1) + opened(2, "R:0.0.0.0:1080:socks", "198.51.100.4:9999"), "connected"),
        (first + CHISEL_START, "disconnected"),
    ):
        chisel_log.write_text(CHISEL_START + log)
        chisel_lab.poll()
        assert chisel_lab.states() == {"socks": state}
    assert len(chisel_lab.api.get("/tunnels")) == 1


def test_chisel_open_session_is_not_connected_while_the_server_is_silent(chisel_lab, chisel_log) -> None:
    chisel_log.write_text(CHISEL_START + opened(1, "R:0.0.0.0:1080:socks"))
    chisel_lab.poll()
    chisel_lab.tool.down = True
    assert "did not answer within" in chisel_lab.poll(3)["last_error"]
    assert chisel_lab.states() == {"socks": "unknown"}


def test_chisel_log_of_uncertain_origin_proves_nothing(chisel_lab, chisel_log) -> None:
    chisel_log.write_text(opened(1, "R:0.0.0.0:1080:socks"))
    assert "may not belong" in chisel_lab.poll()["warnings"][0]
    assert chisel_lab.states() == {"socks": "unknown"}


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"version": "1.10.1"}, "does not log its sessions"),
        ({"health": "<html>"}, "did not answer like Chisel"),
    ],
)
def test_chisel_that_cannot_be_read(chisel_lab, change, message) -> None:
    vars(chisel_lab.tool).update(change)
    assert message in chisel_lab.poll()["last_error"]


def test_chisel_missing_log(chisel_lab, chisel_log) -> None:
    chisel_log.unlink()
    assert "There is no file “chisel.log”" in chisel_lab.poll()["last_error"]


# --- configuration ----------------------------------------------------------


@pytest.mark.parametrize(
    "config",
    [
        {"url": "ftp://x", "log_file": "a"},
        {"url": "http://user:pw@x", "log_file": "a"},
        {"url": "http://x/path", "log_file": "a"},
        {"url": "http://x", "log_file": "../etc/passwd"},
        {"url": "http://x", "log_file": "/etc/passwd"},
        {"url": "http://x", "log_file": "a", "password": "p"},
        {"url": "http://x"},
    ],
)
def test_bad_configuration_is_refused(api, config) -> None:
    api.post(
        "/integrations", 422, operation_id=api.operation, kind="chisel", name="c",
        host_id=api.host(), config=config,
    )  # fmt: skip


def test_links_cannot_lead_out_of_the_folder(chisel_lab, chisel_log, tmp_path_factory) -> None:
    outside = tmp_path_factory.mktemp("outside") / "secret"
    outside.write_text("x")
    chisel_log.unlink()
    chisel_log.symlink_to(outside)
    assert "points outside" in chisel_lab.poll()["last_error"]


def test_available_files_are_listed_by_name(api, integration_files) -> None:
    (integration_files / "b.log").write_text("")
    (integration_files / ".hidden").write_text("")
    (integration_files / "folder").mkdir()
    assert api.client.get(f"{API}/integrations/files").json() == ["b.log"]


def test_an_integration_needs_a_host_of_its_own_operation(api, db_client) -> None:
    foreign = Api(db_client).host()
    config = {"url": "http://x", "log_file": "a"}
    api.post(
        "/integrations", 422, operation_id=api.operation, kind="chisel", name="c",
        host_id=foreign, config=config,
    )  # fmt: skip
