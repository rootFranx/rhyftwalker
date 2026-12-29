"""Infrastructure recorded entirely by hand, and what route analysis makes of it."""
import random
import uuid

import pytest

from app.routing.facts import load
from app.schemas.action import Action
from routing_validation.engine import AskedEngine
from routing_validation.generator import generate
from tests.api import API, Api


@pytest.fixture
def api(db_client) -> Api:
    return Api(db_client)


def ask(api: Api, source: str, target: str, **options) -> dict:
    return api.get("/routes/trace", source=f"host:{source}", destination=f"host:{target}", **options)["interpretations"][0]


class Office:
    """operator =ligolo=> pivot on the internal network with a database. Nothing leads there yet."""

    def __init__(self, api: Api) -> None:
        self.api = api
        self.internal = api.network("10.5.0.0/24", label="internal")
        self.operator = api.host("operator", primary_role="operator")
        self.pivot = api.host("pivot", ip_address="10.5.0.1", network_id=self.internal)
        self.db = api.host("db", ip_address="10.5.0.20", network_id=self.internal)
        self.tunnel = api.tunnel(self.operator, self.pivot, tunnel_type="other", technology="ligolo")
        self.report("connected")

    def report(self, state: str) -> None:
        self.api.patch(f"/tunnels/{self.tunnel}/state", state=state)

    def route(self, status: int | None = None, **extra) -> dict:
        body = {"host_id": self.operator, "destination": "10.5.0.0/24", "tunnel_id": self.tunnel, **extra}
        return self.api.post("/routing-entries", status, **body)


@pytest.fixture
def office(api) -> Office:
    return Office(api)


def test_a_route_recorded_by_hand_makes_a_tunnel_recorded_by_hand_usable(office) -> None:
    api = office.api
    before = ask(api, office.operator, office.db)
    # The tunnel is up, but nothing says that anything is sent into it.
    assert before["outcome"] == "uncertain"
    # What is missing is offered as a form that is filled in already.
    steps = before["routes"][0]["steps"]
    offered = [action for step in steps for action in step["actions"] if action["form"] == "route"]
    assert offered[0]["values"] == {
        "host_id": office.operator, "tunnel_id": office.tunnel, "destination": "10.5.0.0/24", "network_id": office.internal,
    }  # fmt: skip

    made = office.route(network_id=office.internal)
    assert made["evidence_source"] == "manual" and made["review_status"] == "confirmed"
    after = ask(api, office.operator, office.db)
    assert after["outcome"] == "reachable"
    [step] = [step for step in after["routes"][0]["steps"] if step["tunnel_id"]]
    assert step["tunnel_id"] == office.tunnel
    [event] = api.events("route_added")
    assert event["payload"]["record"]["destination"] == "10.5.0.0/24" and event["source"] == "user"


def test_an_edited_route_changes_the_answer(office) -> None:
    api, route = office.api, office.route()
    assert ask(api, office.operator, office.db)["outcome"] == "reachable"
    api.patch(f"/routing-entries/{route['id']}", destination="10.6.0.0/24")
    assert ask(api, office.operator, office.db)["outcome"] == "unreachable"
    api.patch(f"/routing-entries/{route['id']}", destination="10.5.0.0/24", protocol="udp")
    assert ask(api, office.operator, office.db, port=443, protocol="tcp")["outcome"] == "unreachable"
    assert ask(api, office.operator, office.db, port=53, protocol="udp")["outcome"] == "reachable"
    # Only what changed is logged, with what it was.
    assert [e["payload"]["changes"] for e in api.events("route_updated")] == [
        {"destination": "10.6.0.0/24"},
        {"destination": "10.5.0.0/24", "protocol": "udp"},
    ]


def test_the_better_metric_wins_and_can_be_corrected(office) -> None:
    api = office.api
    good = office.route(metric=50)
    dead = api.post("/routing-entries", host_id=office.operator, destination="10.5.0.0/24", interface_name="nowhere0", metric=10)
    assert ask(api, office.operator, office.db)["outcome"] != "reachable"
    api.patch(f"/routing-entries/{dead['id']}", metric=100)
    assert ask(api, office.operator, office.db)["outcome"] == "reachable"
    assert api.one("/routing-entries", good["id"])["metric"] == 50


def test_a_gateway_recorded_by_hand_carries_traffic(api) -> None:
    lan, deep = api.network("10.1.0.0/24"), api.network("10.9.0.0/24")
    me = api.host("me", ip_address="10.1.0.1", network_id=lan)
    gateway = api.host("gateway", ip_address="10.1.0.2", network_id=lan)
    api.post("/network-interfaces", host_id=gateway, ip_address="10.9.0.1", network_id=deep)
    target = api.host("target", ip_address="10.9.0.5", network_id=deep)
    assert ask(api, me, target)["outcome"] == "unreachable"
    api.post("/routing-entries", host_id=me, destination="10.9.0.0/24", gateway="10.1.0.2")
    # That another host passes traffic on is never certain.
    assert ask(api, me, target)["outcome"] in ("reachable", "uncertain")


@pytest.mark.parametrize(
    ("extra", "message"),
    [
        ({"tunnel_id": None}, "Say where it goes"),
        ({"gateway": "10.5.0.1"}, "not both"),
        ({"tunnel_id": None, "gateway": "fd00::1"}, "same IP version"),
        ({"tunnel_id": None, "gateway": "127.0.0.1"}, "cannot be a gateway"),
        ({"destination": "10.5.0.7/24"}, "host bits"),
        ({"destination": "127.0.0.0/8"}, "says nothing"),
        ({"metric": -1}, "greater than or equal"),
        ({"protocol": "icmp"}, "tcp"),
        ({"unexpected": 1}, "Extra inputs"),
    ],
)
def test_a_route_that_makes_no_sense_is_refused(office, extra, message) -> None:
    body = {"host_id": office.operator, "destination": "10.5.0.0/24", "tunnel_id": office.tunnel, **extra}
    response = office.api.client.post(f"{API}/routing-entries", json=body)
    assert response.status_code == 422 and message in response.text
    assert office.api.get("/routing-entries") == []


def test_a_route_only_refers_to_its_own_surroundings(office) -> None:
    api = office.api
    # The tunnel starts elsewhere.
    api.post("/routing-entries", 422, host_id=office.pivot, destination="10.5.0.0/24", tunnel_id=office.tunnel)
    # The network has another range.
    office.route(422, network_id=api.network("10.7.0.0/24"))
    # A forwarded port is not a way for anything else.
    port = api.tunnel(office.operator, office.pivot, tunnel_type="port_forward", listener_port=8080, listener_protocol="tcp")
    office.route(422, tunnel_id=port)
    # Another operation's records.
    other = Api(api.client)
    office.route(422, network_id=other.network("10.5.0.0/24"))
    assert api.get("/routing-entries") == []


def test_following_the_advice_about_a_missing_protocol_gives_it_a_route(office) -> None:
    api = office.api
    office.route(protocol="tcp", metric=5)
    found = ask(api, office.operator, office.db, port=53, protocol="udp")
    assert found["outcome"] == "unreachable"
    reasons = [*found["reasons"], *(s["blocked"] for r in found["unavailable"] for s in r["steps"] if s["blocked"])]
    offered = [a for reason in reasons for a in reason["actions"] if a["form"] == "route" and a["values"].get("protocol") == "udp"]
    assert offered[0]["values"] == {"host_id": office.operator, "destination": "10.5.0.0/24", "protocol": "udp"}
    # The advice leaves out where it goes, which only the operator knows.
    office.route(**offered[0]["values"])
    assert ask(api, office.operator, office.db, port=53, protocol="udp")["routes"]
    assert ask(api, office.operator, office.db, port=443, protocol="tcp")["routes"]


def test_the_same_route_is_not_recorded_twice(office) -> None:
    first = office.route()
    office.route(409)
    office.route(metric=5, protocol="tcp")
    office.api.review("reject", "route", first["id"])
    assert "Accept it again" in office.route(409)["detail"]


def test_an_archived_operation_takes_no_routes(office) -> None:
    api, route = office.api, office.route()
    api.set_status("archived")
    office.route(409, metric=7)
    api.patch(f"/routing-entries/{route['id']}", 409, metric=7)


def test_routes_need_a_session(anonymous_client) -> None:
    assert anonymous_client.get(f"{API}/routing-entries").status_code == 401
    assert anonymous_client.post(f"{API}/routing-entries", json={}).status_code == 401


def test_the_kind_of_a_tunnel_recorded_by_hand_can_be_corrected(office) -> None:
    api = office.api
    wrong = api.tunnel(office.operator, office.pivot, tunnel_type="port_forward")
    api.patch(f"/tunnels/{wrong}", tunnel_type="other", technology="ligolo", source_host_id=office.operator)
    office.route(tunnel_id=wrong)


# -- advice ------------------------------------------------------------------------


def _check(action: Action, records: dict[str, set[str]]) -> None:
    assert (action.form is None) != (action.page is None), action
    if action.form is None:
        return
    values = action.values
    needs = {
        "route": {"host_id"}, "route-edit": {"id"}, "tunnel-edit": {"id"}, "tunnel-state": {"id"}, "interface-edit": {"id"},
        "network-merge": {"id", "duplicate_id"}, "network-edit": {"id"}, "host-edit": {"id"},
    }.get(action.form, set())  # fmt: skip
    assert needs <= values.keys(), action
    kind = {"route-edit": "entry", "tunnel-edit": "tunnel", "tunnel-state": "tunnel", "interface-edit": "interface",
            "network-merge": "network", "network-edit": "network", "host-edit": "host"}.get(action.form)  # fmt: skip
    refers = {"id": kind, "duplicate_id": "network", "host_id": "host", "source_host_id": "host", "target_host_id": "host",
              "tunnel_id": "tunnel", "network_id": "network"}  # fmt: skip
    for name, type_ in refers.items():
        if name in values and type_:
            assert values[name] in records[type_], action


@pytest.mark.parametrize("seed", [1, 2, 3])
def test_every_piece_of_advice_can_be_acted_on(seed) -> None:
    """Over random networks: a remedy always comes with a form or page, and never one about something unknown."""
    advised = set()
    for number in range(250):
        case = generate(seed, number)[0]
        engine = AskedEngine(case)
        facts = engine.facts
        records = {
            "host": set(facts.hosts), "network": set(facts.networks), "tunnel": set(facts.tunnels),
            "entry": {e.id for e in facts.entries}, "interface": {i.id for i in facts.interfaces},
        }  # fmt: skip
        hosts = sorted(facts.hosts)
        pick = random.Random(f"{seed}/{number}")
        for _ in range(4):
            answer = engine.trace(f"host:{pick.choice(hosts)}", f"host:{pick.choice(hosts)}")
            for reason in [reason for found in answer for reason in found.reasons]:
                assert bool(reason.remedy) == bool(reason.actions), reason
                if reason.remedy:
                    advised.add(reason.code)
                for action in reason.actions:
                    _check(action, records)
    assert len(advised) >= 8, advised


def test_the_records_the_engine_reads_include_the_protocol(office, db_session) -> None:
    office.route(protocol="tcp")
    [entry] = load(db_session, uuid.UUID(office.api.operation)).entries
    assert entry.protocol == "tcp"
