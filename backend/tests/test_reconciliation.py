"""How observations become records: identity, provenance, conflicts, staleness."""
import uuid
from datetime import datetime, timedelta, timezone

import pytest

from app.ingest.reconcile import reconcile, source_lost
from app.ingest.records import (
    ObservedHost,
    ObservedInterface,
    ObservedRoute,
    ObservedTunnel,
    Snapshot,
    Source,
    interface_details,
    route_destination,
)
from app.models.provenance import STALE_AFTER, SourceKind
from app.models.tunnel import TunnelState, TunnelTechnology, TunnelType
from tests.api import Api

NOW = datetime.now(timezone.utc) - timedelta(minutes=30)
AGENT_A = Source(SourceKind.LIGOLO, "a", "ligolo a")
AGENT_B = Source(SourceKind.CHISEL, "b", "chisel b")
REAL_MAC = "00:1b:21:aa:bb:cc"
VIRTUAL_MAC = "02:42:ac:11:00:02"


@pytest.fixture
def api(db_client) -> Api:
    return Api(db_client)


@pytest.fixture
def observe(api, db_session):
    def run(*, source: Source = AGENT_A, minutes: int = 0, **content) -> dict:
        snapshot = Snapshot(source=source, observed_at=NOW + timedelta(minutes=minutes), **content)
        counts = reconcile(db_session, uuid.UUID(api.operation), snapshot)
        db_session.commit()
        db_session.expire_all()
        return counts

    return run


def web(address: str = "10.0.0.5", key: str = "k", hostname: str | None = "web", **extra) -> dict:
    return {
        "hosts": [ObservedHost(key=key, hostname=hostname)],
        "interfaces": [ObservedInterface(key, address, "eth0", cidr="10.0.0.0/24", **extra)],
    }


def tunnel(state: TunnelState, proxy: str) -> dict:
    return {
        "hosts": [ObservedHost("proxy", host_id=uuid.UUID(proxy)), ObservedHost("agent", "pivot")],
        "tunnels": [
            ObservedTunnel(
                "t", TunnelTechnology.LIGOLO, TunnelType.OTHER, "proxy", "agent", state
            )
        ],
    }


# --- normalisation ----------------------------------------------------------


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("10.0.0.5/24", ("10.0.0.5", "10.0.0.0/24")),
        ("10.0.0.5/32", ("10.0.0.5", None)),
        ("2001:DB8::1/64", ("2001:db8::1", "2001:db8::/64")),
        ("127.0.0.1/8", None),
        ("169.254.3.4/16", None),
        ("fe80::1/64", None),
    ],
)
def test_addresses_are_normalised(value, expected) -> None:
    assert interface_details(value) == expected


def test_route_destinations_are_normalised() -> None:
    assert route_destination("default") == "0.0.0.0/0"
    assert route_destination("10.1.2.3/16") == "10.1.0.0/16"
    assert route_destination("224.0.0.0/4") is None
    assert route_destination("127.0.0.0/8") is None


# --- identity ---------------------------------------------------------------


def test_repeating_an_observation_creates_nothing_and_edits_nothing(api, observe) -> None:
    assert observe(**web())["created"] == 3  # host, network, interface
    before = api.get("/hosts")[0]
    counts = observe(minutes=5, **web())
    assert (counts["created"], counts["updated"], counts["unchanged"]) == (0, 0, 3)
    after = api.get("/hosts")[0]
    assert after["updated_at"] == before["updated_at"]
    assert after["last_observed_at"] > before["last_observed_at"]
    assert len(api.get("/networks")) == len(api.get("/network-interfaces")) == 1


def test_a_discovered_record_is_marked_as_such(api, observe) -> None:
    observe(**web())
    host = api.get("/hosts")[0]
    assert (host["review_status"], host["evidence_source"]) == ("discovered", "ligolo a")
    assert (host["confirmed_fields"], host["primary_role"]) == ([], "unknown")
    observation = api.get("/observations", entity_id=host["id"])[0]
    assert observation["data"]["fields"] == {"hostname": "web"}
    assert [e["event_type"] for e in api.events("record_discovered")] == ["record_discovered"] * 3


def test_same_range_behind_two_hosts_is_two_networks(api, observe) -> None:
    observe(
        hosts=[ObservedHost("p1", "pivot-1"), ObservedHost("p2", "pivot-2")],
        interfaces=[
            ObservedInterface("p1", "192.168.1.5", cidr="192.168.1.0/24"),
            ObservedInterface("p2", "192.168.1.5", cidr="192.168.1.0/24"),
        ],
    )
    placed = {i["network_id"] for i in api.get("/network-interfaces")}
    assert len(api.get("/hosts")) == len(api.get("/networks")) == len(placed) == 2


def test_one_host_with_several_interfaces_is_one_host(api, observe) -> None:
    observe(
        hosts=[ObservedHost("p", "pivot")],
        interfaces=[
            ObservedInterface("p", "10.0.0.5", "eth0", cidr="10.0.0.0/24"),
            ObservedInterface("p", "10.9.0.5", "eth1", cidr="10.9.0.0/24"),
            ObservedInterface("p", "10.0.0.6", "eth0", cidr="10.0.0.0/24"),
        ],
    )
    assert len(api.get("/hosts")) == 1
    assert len(api.get("/network-interfaces")) == 3
    assert len(api.get("/networks")) == 2


def test_two_sources_agree_on_a_host_by_name_and_address(api, observe) -> None:
    observe(**web())
    observe(source=AGENT_B, **web(key="other", hostname="WEB"))
    [host] = api.get("/hosts")
    assert len(api.get("/observations", entity_id=host["id"])) == 2


@pytest.mark.parametrize(
    ("mac", "hosts"),
    [(REAL_MAC, 1), (VIRTUAL_MAC, 2)],
    ids=["burned-in MAC identifies", "locally administered MAC does not"],
)
def test_matching_by_mac(api, observe, mac, hosts) -> None:
    observe(**web(hostname=None, mac=mac))
    observe(source=AGENT_B, **web(key="other", hostname=None, mac=mac))
    assert len(api.get("/hosts")) == hosts


def test_same_address_alone_does_not_merge_hosts(api, observe) -> None:
    observe(**web(hostname="alpha"))
    observe(source=AGENT_B, **web(key="other", hostname="beta"))
    observe(source=Source(SourceKind.DISCOVERY, "c", "c"), **web(key="x", hostname=None))
    assert len(api.get("/hosts")) == 3


def test_generic_hostnames_do_not_merge_hosts(api, observe) -> None:
    observe(**web(hostname="localhost"))
    observe(source=AGENT_B, **web(key="other", hostname="localhost"))
    assert len(api.get("/hosts")) == 2


def test_a_scan_finds_the_host_already_declared_on_that_network(api, observe) -> None:
    network = api.network("10.0.0.0/24")
    host = api.host("declared")
    api.post("/network-interfaces", host_id=host, network_id=network, ip_address="10.0.0.5")
    observe(
        hosts=[ObservedHost("10.0.0.5", observed_name="10.0.0.5")],
        interfaces=[ObservedInterface("10.0.0.5", "10.0.0.5", network_id=uuid.UUID(network))],
    )
    [found] = api.get("/hosts")
    assert (found["id"], found["hostname"], found["review_status"]) == (host, "declared", "confirmed")
    assert found["observed_name"] == "10.0.0.5"


def test_sources_do_not_cross_operations(api, observe, db_client) -> None:
    other = Api(db_client)
    observe(**web())
    assert other.get("/hosts") == other.get("/observations") == []


# --- operator-confirmed values ----------------------------------------------


def test_a_value_the_operator_set_is_never_overwritten(api, observe) -> None:
    observe(**web(hostname="reported"))
    host = api.get("/hosts")[0]["id"]
    api.patch(f"/hosts/{host}", hostname="corrected")
    assert observe(minutes=1, **web(hostname="reported"))["conflicts"] == 1
    assert api.one("/hosts", host)["hostname"] == "corrected"
    [observation] = api.get("/observations", entity_id=host)
    assert observation["conflicts"]["hostname"] == {
        "recorded": "corrected",
        "reported": "reported",
        "dismissed": False,
    }
    # The same disagreement is not announced again.
    assert observe(minutes=2, **web(hostname="reported"))["conflicts"] == 0
    assert len(api.events("observation_conflict")) == 1


def test_an_unconfirmed_value_follows_its_source(api, observe) -> None:
    observe(**web(hostname="old"))
    observe(minutes=1, **web(hostname="new"))
    [host] = api.get("/hosts")
    assert host["hostname"] == "new"
    [change] = api.events("record_changed")
    assert change["payload"]["changes"] == {"hostname": {"from": "old", "to": "new"}}


def test_two_live_sources_that_disagree_do_not_take_turns(api, observe) -> None:
    observe(**web(hostname="first", mac=REAL_MAC))
    for minute in (1, 2):
        observe(source=AGENT_B, minutes=minute, **web(key="b", hostname="second", mac=REAL_MAC))
        observe(minutes=minute, **web(hostname="first", mac=REAL_MAC))
    assert [h["hostname"] for h in api.get("/hosts")] == ["first"]
    assert len(api.events("observation_conflict")) == 1
    assert api.events("record_changed") == []


def test_conflicts_can_be_settled_either_way(api, observe) -> None:
    observe(**web(hostname="reported"))
    host = api.get("/hosts")[0]["id"]
    api.patch(f"/hosts/{host}", hostname="mine")
    observe(minutes=1, **web(hostname="reported"))
    observation = api.get("/observations", entity_id=host)[0]["id"]

    kept = api.post(f"/observations/{observation}/settle", field="hostname", use="recorded")
    assert kept["conflicts"]["hostname"]["dismissed"] is True
    observe(minutes=2, **web(hostname="reported"))
    assert api.get("/observations", entity_id=host)[0]["conflicts"]["hostname"]["dismissed"] is True

    # A different report is a new question.
    observe(minutes=3, **web(hostname="another"))
    assert api.get("/observations", entity_id=host)[0]["conflicts"]["hostname"]["dismissed"] is False
    api.post(f"/observations/{observation}/settle", field="hostname", use="reported")
    assert api.one("/hosts", host)["hostname"] == "another"
    api.post(f"/observations/{observation}/settle", 409, field="hostname", use="reported")


# --- review -----------------------------------------------------------------


def test_accepting_confirms_the_present_values(api, observe) -> None:
    observe(**web())
    host = api.get("/hosts")[0]["id"]
    assert api.review("accept", "host", host) == {"changed": 1}
    accepted = api.one("/hosts", host)
    assert (accepted["review_status"], accepted["confirmed_fields"]) == ("confirmed", ["hostname"])
    observe(minutes=1, **web(hostname="other"))
    assert api.one("/hosts", host)["hostname"] == "web"


def test_a_rejected_host_stays_hidden_when_seen_again(api, observe) -> None:
    observe(**web())
    host = api.get("/hosts")[0]["id"]
    api.review("reject", "host", host)
    assert observe(minutes=1, **web())["created"] == 0
    assert api.get("/hosts") == api.get("/network-interfaces") == []
    assert len(api.get("/hosts", include_rejected=True)) == 1
    api.review("accept", "host", host)
    assert len(api.get("/network-interfaces")) == 1


def test_a_rejected_host_is_left_out_of_routes(api, observe) -> None:
    proxy = api.host("proxy")
    observe(**tunnel(TunnelState.CONNECTED, proxy))
    agent = next(h["id"] for h in api.get("/hosts") if h["hostname"] == "pivot")
    reach = lambda: api.get("/routes/reachable", source_host_id=proxy)["reachable_host_ids"]  # noqa: E731
    assert agent in reach()
    api.review("reject", "host", agent)
    assert reach() == [proxy]


def test_a_host_with_accepted_records_cannot_be_rejected(api) -> None:
    a, b = api.host("a"), api.host("b")
    api.tunnel(a, b)
    detail = api.review("reject", "host", a, 409)["detail"]
    assert "accepted" in detail
    assert len(api.get("/hosts")) == 2


def test_review_refuses_records_of_another_operation(api, db_client) -> None:
    foreign = Api(db_client).host("foreign")
    api.review("accept", "host", foreign, 404)


# --- merging ----------------------------------------------------------------


def test_merging_hosts_moves_everything_and_survives_rediscovery(api, observe) -> None:
    keep, far = api.host("web-01"), api.host("far")
    tunnel_id = api.tunnel(far, keep)
    observe(**web(hostname="web"))
    duplicate = next(h["id"] for h in api.get("/hosts") if h["hostname"] == "web")
    second = api.tunnel(duplicate, far)
    merged = api.post(f"/hosts/{keep}/merge", duplicate_id=duplicate)
    assert (merged["hostname"], merged["review_status"]) == ("web-01", "confirmed")
    assert {h["id"] for h in api.get("/hosts")} == {keep, far}
    assert [i["host_id"] for i in api.get("/network-interfaces")] == [keep]
    assert api.one("/tunnels", second)["source_host_id"] == keep
    assert api.one("/tunnels", tunnel_id)["target_host_id"] == keep
    assert observe(minutes=1, **web(hostname="web"))["created"] == 0


def test_merging_hosts_joined_by_a_tunnel_is_refused(api) -> None:
    a, b = api.host("a"), api.host("b")
    api.tunnel(a, b)
    api.post(f"/hosts/{a}/merge", 409, duplicate_id=b)
    api.post(f"/hosts/{a}/merge", 422, duplicate_id=a)


def test_merging_networks(api, observe) -> None:
    keep = api.network("10.0.0.0/24", label="office")
    observe(**web())
    duplicate = next(n["id"] for n in api.get("/networks") if n["label"] is None)
    api.post(f"/networks/{keep}/merge", duplicate_id=duplicate)
    assert observe(minutes=1, **web())["created"] == 0
    assert [i["network_id"] for i in api.get("/network-interfaces")] == [keep]
    other = api.network("10.0.1.0/24")
    assert "different ranges" in api.post(f"/networks/{keep}/merge", 409, duplicate_id=other)["detail"]


def address(api: Api, host: str, network: str, ip: str) -> str:
    return api.post("/network-interfaces", host_id=host, network_id=network, ip_address=ip)["id"]


def test_merging_hosts_and_then_their_networks_leaves_each_address_once(api, observe) -> None:
    office = api.network("10.0.0.0/24", label="office")
    keep, other = api.host("web-01"), api.host("other")
    recorded = address(api, keep, office, "10.0.0.5")
    api.post("/notes", entity_type="interface", entity_id=recorded, body="from the plan")
    observe(**web(mac="00:1b:21:00:00:07"))
    duplicate = next(h["id"] for h in api.get("/hosts") if h["hostname"] == "web")
    seen_on = next(n["id"] for n in api.get("/networks") if n["label"] is None)
    [seen] = [i for i in api.get("/network-interfaces") if i["network_id"] == seen_on]
    api.post("/notes", entity_type="interface", entity_id=seen["id"], body="from the scan")
    # The same address on another host, and another address on the same one, are not duplicates.
    address(api, other, seen_on, "10.0.0.5")
    address(api, keep, seen_on, "10.0.0.6")
    api.post(f"/hosts/{keep}/merge", duplicate_id=duplicate)
    api.post(f"/networks/{office}/merge", duplicate_id=seen_on)

    interfaces = api.get("/network-interfaces")
    assert {i["network_id"] for i in interfaces} == {office}
    assert sorted((i["host_id"], i["ip_address"]) for i in interfaces) == sorted(
        [(keep, "10.0.0.5"), (keep, "10.0.0.6"), (other, "10.0.0.5")]
    )
    # The one kept has what both knew, and everything said about either.
    kept = api.one("/network-interfaces", recorded)
    assert (kept["interface_name"], kept["mac_address"]) == ("eth0", "00:1b:21:00:00:07")
    assert kept["last_observed_at"] == seen["last_observed_at"] and kept["review_status"] == "confirmed"
    assert len(api.get("/observations", entity_id=recorded)) == 1
    assert {n["body"] for n in api.get("/notes") if n["entity_id"] == recorded} == {"from the plan", "from the scan"}
    [event] = [e for e in api.events("records_merged") if e["entity_type"] == "network"]
    assert [i["id"] for i in event["payload"]["merged_interfaces"]] == [seen["id"]]
    # Seen again, it is recognised and not recorded a second time.
    assert observe(minutes=1, **web(mac="00:1b:21:00:00:07"))["created"] == 0
    assert len(api.get("/network-interfaces")) == 3


def test_merging_networks_does_not_hide_an_address_behind_a_rejected_one(api, observe) -> None:
    observe(**web())
    [rejected] = api.get("/network-interfaces")
    api.review("reject", "interface", rejected["id"])
    other = api.network("10.0.0.0/24", label="office")
    live = address(api, rejected["host_id"], other, "10.0.0.5")
    api.post(f"/networks/{rejected['network_id']}/merge", duplicate_id=other)
    assert [i["id"] for i in api.get("/network-interfaces")] == [live]


def test_moving_an_interface_to_another_network_sticks(api, observe) -> None:
    observe(**web())
    right = api.network("10.0.0.0/24", label="the right one")
    interface = api.get("/network-interfaces")[0]["id"]
    api.patch(f"/network-interfaces/{interface}", network_id=right)
    assert observe(minutes=1, **web())["conflicts"] == 0
    assert api.get("/network-interfaces")[0]["network_id"] == right


# --- absence and staleness --------------------------------------------------


def test_what_a_source_stops_seeing_goes_stale_and_can_return(api, observe) -> None:
    observe(**web())
    assert observe(minutes=1)["missing"] == 3
    assert [h["is_stale"] for h in api.get("/hosts")] == [True]
    assert observe(minutes=2)["missing"] == 0
    observe(minutes=3, **web())
    assert [h["is_stale"] for h in api.get("/hosts")] == [False]
    assert len(api.events("record_missing", "record_seen_again")) == 6


def test_absence_means_nothing_outside_what_was_covered(api, observe) -> None:
    observe(**web())
    assert observe(minutes=1, covers=lambda _type, _key: False)["missing"] == 0


def test_a_record_another_source_still_sees_is_not_stale(api, observe) -> None:
    observe(**web(mac=REAL_MAC))
    observe(source=AGENT_B, **web(key="b", mac=REAL_MAC))
    observe(minutes=1)
    assert [h["is_stale"] for h in api.get("/hosts")] == [False]


def test_old_observations_are_stale_but_manual_records_are_not(api, observe) -> None:
    api.host("manual")
    observe(minutes=-int(STALE_AFTER.total_seconds() // 60) - 60, **web())
    assert {h["hostname"]: h["is_stale"] for h in api.get("/hosts")} == {"manual": False, "web": True}


def test_a_repeated_old_report_does_not_refresh(api, observe) -> None:
    observe(hosts=[ObservedHost("k", "web", fresh=False)])
    before = api.get("/hosts")[0]["last_observed_at"]
    observe(minutes=5, hosts=[ObservedHost("k", "web", fresh=False)])
    assert api.get("/hosts")[0]["last_observed_at"] == before


# --- tunnels and routes -----------------------------------------------------


def test_tunnel_state_follows_the_source_and_is_logged_once(api, observe) -> None:
    proxy = api.host("proxy")
    for minute, state in enumerate(
        (TunnelState.CONNECTED, TunnelState.CONNECTED, TunnelState.DISCONNECTED)
    ):
        observe(minutes=minute, **tunnel(state, proxy))
    [recorded] = api.get("/tunnels")
    assert recorded["state"] == "disconnected"
    assert recorded["last_verified_at"] is not None
    states = [e["payload"]["reported_state"] for e in api.events("tunnel_state_reported")]
    assert states == ["connected", "disconnected"]


def test_a_tunnel_the_source_no_longer_lists_is_disconnected(api, observe) -> None:
    proxy = api.host("proxy")
    observe(**tunnel(TunnelState.CONNECTED, proxy))
    observe(minutes=1, hosts=[ObservedHost("proxy", host_id=uuid.UUID(proxy))])
    [recorded] = api.get("/tunnels")
    assert (recorded["state"], recorded["is_stale"]) == ("disconnected", True)


def test_losing_the_source_makes_live_tunnels_unknown(api, observe, db_session) -> None:
    proxy = api.host("proxy")
    observe(**tunnel(TunnelState.CONNECTED, proxy))
    lose = lambda: source_lost(  # noqa: E731
        db_session, uuid.UUID(api.operation), AGENT_A, NOW + timedelta(minutes=1)
    )
    assert (lose(), lose()) == (1, 0)
    assert api.get("/tunnels")[0]["state"] == "unknown"


def test_a_declared_tunnel_is_adopted_not_duplicated(api, observe) -> None:
    proxy, pivot = api.host("proxy"), api.host("pivot")
    declared = api.tunnel(proxy, pivot, technology="ligolo")
    found = tunnel(TunnelState.CONNECTED, proxy)
    found["hosts"][1].host_id = uuid.UUID(pivot)
    observe(**found)
    [recorded] = api.get("/tunnels")
    assert (recorded["id"], recorded["state"]) == (declared, "connected")
    # It was declared as SOCKS, which the operator's word keeps.
    assert recorded["tunnel_type"] == "socks"


def test_ambiguous_declared_tunnels_are_left_alone(api, observe) -> None:
    proxy, pivot = api.host("proxy"), api.host("pivot")
    for _ in range(2):
        api.tunnel(proxy, pivot, technology="ligolo")
    found = tunnel(TunnelState.CONNECTED, proxy)
    found["hosts"][1].host_id = uuid.UUID(pivot)
    observe(**found)
    assert sorted(t["state"] for t in api.get("/tunnels")) == ["connected", "unknown", "unknown"]


def test_a_route_into_a_tunnel_leads_to_the_network_behind_it(api, observe) -> None:
    proxy = api.host("proxy")
    found = tunnel(TunnelState.CONNECTED, proxy)
    found["interfaces"] = [ObservedInterface("agent", "10.5.0.2", "eth0", cidr="10.5.0.0/24")]
    found["routes"] = [
        ObservedRoute("proxy", "10.5.0.0/24", interface_name="ligolo", tunnel_key="t"),
        ObservedRoute("proxy", "10.6.0.0/24", interface_name="ligolo", tunnel_key="t"),
        ObservedRoute("proxy", "0.0.0.0/0", gateway="192.0.2.1", interface_name="eth0"),
    ]
    assert observe(**found)["created"] > 0
    assert observe(minutes=1, **found)["created"] == 0
    networks = {n["cidr"]: n["id"] for n in api.get("/networks")}
    assert set(networks) == {"10.5.0.0/24", "10.6.0.0/24"}
    [recorded] = api.get("/tunnels")
    routes = {r["destination"]: r for r in api.get("/routing-entries")}
    assert routes["10.5.0.0/24"]["network_id"] == networks["10.5.0.0/24"]
    assert routes["10.5.0.0/24"]["tunnel_id"] == recorded["id"]
    assert routes["0.0.0.0/0"]["network_id"] is None
