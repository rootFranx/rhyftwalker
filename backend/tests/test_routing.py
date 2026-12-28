"""What the route engine concludes from realistic records, without a database.

tests/lab.py builds the networks. Each section is one question an operator asks.
"""
import pytest

from tests.lab import CHISEL, LIGOLO, Lab, ago, branch_office, codes, hosts, tunnels


def branches() -> Lab:
    """Two branch offices with the same addresses, each behind a pivot of its own."""
    lab = Lab()
    lab.net("A", "10.5.0.0/24")
    lab.net("B", "10.5.0.0/24")
    lab.host("operator")
    lab.host("pivot-a", A="10.5.0.1")
    lab.host("pivot-b", B="10.5.0.1")
    lab.host("files-a", A="10.5.0.20")
    lab.host("files-b", B="10.5.0.20")
    return lab


# --- directly attached, and through one pivot ---------------------------------


def test_a_neighbour_is_reached_without_any_tunnel() -> None:
    lab = Lab()
    lab.net("lan", "192.168.1.0/24")
    lab.host("operator", lan="192.168.1.10")
    lab.host("printer", lan="192.168.1.50")
    found = lab.ask("operator", "printer")
    assert found.outcome == "reachable"
    assert [step.kind for step in found.routes[0].steps] == ["attached", "delivery"]
    assert found.routes[0].carries == "Any traffic"


def test_a_host_on_the_pivots_network_is_reached_through_the_pivot() -> None:
    found = branch_office().ask("operator", "db")
    assert found.outcome == "reachable"
    [route] = found.routes
    assert hosts(route) == ["operator", "pivot", "db"]
    assert [step.kind for step in route.steps] == ["tunnel", "attached", "delivery"]
    assert [step.network_id for step in route.steps] == [None, "internal", "internal"]


def test_being_a_neighbour_is_not_being_in_control() -> None:
    """A host with two networks does not pass traffic on unless something recorded says so."""
    lab = branch_office()
    lab.net("vault", "10.9.0.0/24")
    lab.iface("db", "vault", "10.9.0.1")
    lab.host("secrets", vault="10.9.0.5")
    found = lab.ask("operator", "secrets")
    assert found.outcome == "unreachable"
    assert codes(found) == ["no_path_to_pivot"]
    assert "db is attached to vault" in found.reasons[0].message


def test_several_hops() -> None:
    lab = branch_office()
    lab.net("vault", "10.9.0.0/24")
    lab.iface("db", "vault", "10.9.0.1")
    lab.host("secrets", vault="10.9.0.5")
    lab.tunnel("t2", "pivot", "db")
    [route] = lab.ask("operator", "secrets").routes
    assert hosts(route) == ["operator", "pivot", "db", "secrets"]
    assert tunnels(route) == ["t", "t2"]


def test_a_tunnel_only_leads_one_way() -> None:
    assert branch_office().outcome("pivot", "operator") == "unreachable"


# --- networks as source and destination ----------------------------------------


def test_host_to_network() -> None:
    found = branch_office().ask("operator", "internal")
    assert found.outcome == "reachable"
    assert found.routes[0].steps[-1].to.id == "internal"


def test_network_to_host_and_network_name_the_host_that_leads_out() -> None:
    lab = Lab()
    lab.net("office", "10.1.0.0/24")
    lab.net("plant", "10.2.0.0/24")
    lab.host("desk", office="10.1.0.5")
    lab.host("jump", office="10.1.0.9", plant="10.2.0.1")
    lab.host("plc", plant="10.2.0.7")
    for target in ("plant", "plc"):
        found = lab.ask("office", target)
        assert found.outcome == "reachable"
        assert [hosts(route)[0] for route in found.routes] == ["office (10.1.0.0/24)"]
        assert found.routes[0].steps[0].kind == "member"
        assert found.routes[0].steps[0].to.id == "jump"


def test_a_network_reaches_its_own_hosts_directly() -> None:
    found = branch_office().ask("internal", "db")
    assert [[step.kind for step in route.steps] for route in found.routes] == [["delivery"]]


def test_a_network_nobody_is_on_leads_nowhere() -> None:
    lab = branch_office()
    lab.net("empty", "10.8.0.0/24")
    assert codes(lab.ask("empty", "db"))[0] == "source_isolated"


# --- several interfaces, several ways -------------------------------------------


def test_every_interface_of_a_host_counts() -> None:
    lab = Lab()
    lab.net("one", "10.1.0.0/24")
    lab.net("two", "10.2.0.0/24")
    lab.host("operator", one="10.1.0.2", two="10.2.0.2")
    lab.host("server", one="10.1.0.9", two="10.2.0.9")
    found = lab.ask("operator", "server")
    assert [route.steps[0].network_id for route in found.routes] == ["one", "two"]
    assert lab.ask("operator", "10.2.0.9").routes[0].steps[-1].interface_ids == ["server@two"]


def test_parallel_tunnels_are_separate_routes() -> None:
    lab = branch_office()
    lab.tunnel("second", "operator", "pivot", port=1081)
    found = lab.ask("operator", "db")
    assert [tunnels(route) for route in found.routes] == [["t"], ["second"]]
    assert len({route.key for route in found.routes}) == 2


def test_independent_pivots_are_alternatives() -> None:
    lab = branch_office()
    lab.host("other", internal="10.5.0.2")
    lab.tunnel("u", "operator", "other", state="unknown")
    found = lab.ask("operator", "db")
    assert [hosts(route)[1] for route in found.routes] == ["pivot", "other"]
    assert [route.outcome for route in found.routes] == ["reachable", "uncertain"]
    assert len(lab.ask("operator", "db", count=1).routes) == 1


def test_a_longer_route_that_is_up_beats_a_shorter_one_that_may_not_be() -> None:
    lab = branch_office()
    lab.tunnel("direct", "operator", "db", state="unknown")
    assert tunnels(lab.ask("operator", "db").routes[0]) == ["t"]


def test_a_route_never_passes_a_host_twice() -> None:
    lab = branch_office()
    lab.tunnel("back", "pivot", "operator")
    lab.tunnel("loop", "db", "pivot")
    lab.tunnel("deep", "pivot", "db")
    for route in lab.ask("operator", "db", count=20).routes:
        assert len(set(hosts(route))) == len(hosts(route))


def test_the_same_records_always_give_the_same_answer() -> None:
    def ask() -> str:
        lab = branch_office()
        for n in range(6):
            lab.tunnel(f"p{n}", "operator", "pivot")
        return lab.ask("operator", "db").model_dump_json()

    assert ask() == ask()


# --- overlapping ranges ----------------------------------------------------------


def test_the_same_range_behind_two_pivots_stays_two_networks() -> None:
    lab = branches()
    lab.tunnel("a", "operator", "pivot-a")
    assert lab.outcome("operator", "A") == lab.outcome("operator", "files-a") == "reachable"
    assert lab.outcome("operator", "B") == lab.outcome("operator", "files-b") == "unreachable"


def test_an_address_in_both_is_ambiguous_and_both_are_answered() -> None:
    lab = branches()
    lab.tunnel("a", "operator", "pivot-a")
    lab.tunnel("b", "operator", "pivot-b")
    trace = lab.engine().trace("host:operator", "10.5.0.20")
    assert trace.ambiguous
    assert [(i.host_id, i.network_id, i.outcome) for i in trace.interpretations] == [
        ("files-a", "A", "reachable"),
        ("files-b", "B", "reachable"),
    ]
    assert [hosts(i.routes[0])[1] for i in trace.interpretations] == ["pivot-a", "pivot-b"]


def test_an_unrecorded_address_has_a_meaning_for_each_network() -> None:
    lab = branches()
    lab.tunnel("a", "operator", "pivot-a")
    a, b = lab.all("operator", "10.5.0.77")
    assert (a.network_id, a.outcome, b.network_id, b.outcome) == ("A", "uncertain", "B", "unreachable")
    assert "No recorded host has this address" in a.routes[0].steps[-1].doubts[0]


def test_a_range_and_a_name_can_be_ambiguous_too() -> None:
    lab = branches()
    assert [i.network_id for i in lab.all("operator", "10.5.0.0/24")] == ["A", "B"]
    lab.hosts["files-b"].name = "files-a"
    assert [i.host_id for i in lab.all("operator", "Files-A")] == ["files-a", "files-b"]


def test_a_routed_range_leads_to_the_network_behind_that_pivot_only() -> None:
    """The kernel sends 10.5.0.20 into the first tunnel. The second branch has the
    same address, and gets nothing."""
    lab = branches()
    lab.ligolo("a", "operator", "pivot-a", ("10.5.0.0/24", "A"))
    lab.ligolo("b", "operator", "pivot-b")
    assert lab.outcome("operator", "files-a") == "reachable"
    found = lab.ask("operator", "files-b")
    assert found.outcome == "unreachable"
    assert set(codes(found)) == {"leads_to_other_network", "no_route_through_tunnel"}
    assert any("although the addresses overlap" in reason.message for reason in found.reasons)


def test_equal_routes_for_one_range_leave_it_uncertain_which_is_used() -> None:
    lab = branches()
    lab.ligolo("a", "operator", "pivot-a", ("10.5.0.0/24", "A"))
    lab.ligolo("b", "operator", "pivot-b", ("10.5.0.0/24", "B"))
    for target in ("files-a", "files-b"):
        found = lab.ask("operator", target)
        assert found.outcome == "uncertain"
        assert "2 equal ways" in found.routes[0].steps[0].doubts[0]


def test_the_operators_own_network_hides_the_same_range_behind_a_pivot() -> None:
    lab = branches()
    lab.net("home", "10.5.0.0/24")
    lab.iface("operator", "home", "10.5.0.9")
    lab.ligolo("a", "operator", "pivot-a", ("10.5.0.0/24", "A"))
    found = lab.ask("operator", "files-a")
    assert found.outcome == "unreachable"
    assert "leads_to_other_network" in codes(found) or "route_shadowed" in codes(found)
    # A proxy has its own position in the network, so it is not affected.
    lab.tunnel("proxy", "operator", "pivot-a")
    assert tunnels(lab.ask("operator", "files-a").routes[0]) == ["proxy"]


def test_the_most_specific_route_wins() -> None:
    lab = Lab()
    lab.net("wide", "10.0.0.0/8")
    lab.net("narrow", "10.5.0.0/24")
    lab.host("operator")
    lab.host("one", wide="10.0.0.1")
    lab.host("two", narrow="10.5.0.1")
    lab.host("x", wide="10.5.0.20")
    lab.host("y", narrow="10.5.0.20")
    lab.host("z", wide="10.6.0.20")
    lab.ligolo("w", "operator", "one", ("10.0.0.0/8", "wide"))
    lab.ligolo("n", "operator", "two", ("10.5.0.0/24", "narrow"))
    assert lab.outcome("operator", "y") == "reachable"
    assert lab.outcome("operator", "z") == "reachable"
    hidden = lab.ask("operator", "x")
    assert hidden.outcome == "unreachable"
    assert "takes precedence" in " ".join(r.message for r in hidden.reasons) or "leads_to_other_network" in codes(hidden)


# --- what a tunnel can carry ---------------------------------------------------------


def test_socks_carries_tcp_only() -> None:
    lab = branch_office()
    [route] = lab.ask("operator", "db").routes
    assert route.carries == "TCP connections only"
    assert route.steps[0].capability == "proxy"
    assert "TCP only" in route.steps[0].restrictions[0]
    assert lab.outcome("operator", "db", port=445) == "reachable"
    udp = lab.ask("operator", "db", port=53, protocol="udp")
    assert (udp.outcome, codes(udp)[0]) == ("unreachable", "tcp_only")


def test_a_routed_tunnel_carries_only_what_is_routed_into_it() -> None:
    lab = branch_office()
    lab.net("vault", "10.9.0.0/24")
    lab.iface("pivot", "vault", "10.9.0.1")
    del lab.tunnels["t"]
    lab.ligolo("l", "operator", "pivot", ("10.5.0.0/24", "internal"))
    found = lab.ask("operator", "db")
    assert (found.outcome, found.routes[0].carries) == ("reachable", "Any traffic")
    assert found.routes[0].steps[0].route_id
    missing = lab.ask("operator", "vault")
    assert (missing.outcome, codes(missing)) == ("unreachable", ["no_route_through_tunnel"])
    assert "Add a route for 10.9.0.0/24" in (missing.reasons[0].remedy or "")
    assert lab.outcome("operator", "db", port=53, protocol="udp") == "reachable"


def forwarding(to: str | None = "10.5.0.20:443") -> Lab:
    lab = branch_office()
    del lab.tunnels["t"]
    lab.tunnel("f", "operator", "pivot", "port_forward", by=CHISEL, to=to, port=8443, listens="127.0.0.1")
    return lab


def test_a_forwarded_port_reaches_that_port_and_nothing_else() -> None:
    lab = forwarding()
    found = lab.ask("operator", "db")
    assert found.outcome == "port_only"
    assert [route.port for route in found.routes] == ["tcp/443"]
    assert found.routes[0].carries == "Only tcp/443"
    assert lab.outcome("operator", "db", port=443) == "reachable"
    assert lab.outcome("operator", "db", port=22) == "unreachable"
    assert lab.outcome("operator", "db", port=443, protocol="udp") == "unreachable"
    assert lab.reach("operator") == {
        "operator": "reachable", "pivot": "unreachable", "db": "port_only", "internal": "unreachable",
    }  # fmt: skip


@pytest.mark.parametrize("target", ["internal", "pivot", "10.5.0.21"])
def test_a_forwarded_port_never_opens_the_network_or_the_pivot(target: str) -> None:
    found = forwarding().ask("operator", target)
    assert (found.outcome, codes(found)) == ("unreachable", ["single_port_only"])


def test_a_forward_to_the_pivot_itself() -> None:
    lab = forwarding("127.0.0.1:22")
    assert lab.outcome("operator", "pivot") == "port_only"
    assert lab.outcome("operator", "pivot", port=22) == "reachable"
    assert lab.outcome("operator", "db") == "unreachable"


def test_a_forward_nobody_said_the_end_of_claims_no_port() -> None:
    lab = forwarding(None)
    found = lab.ask("operator", "pivot")
    assert (found.outcome, found.routes[0].port) == ("port_only", "a port nobody recorded")
    assert lab.outcome("operator", "pivot", port=22) == "unreachable"
    assert lab.outcome("operator", "db") == "unreachable"


def test_a_forward_only_means_the_address_on_the_network_of_its_pivot() -> None:
    lab = branches()
    lab.tunnel("f", "operator", "pivot-b", "port_forward", to="10.5.0.20:443", port=8443)
    assert lab.outcome("operator", "files-a") == "unreachable"
    assert lab.outcome("operator", "files-b") == "port_only"
    a, b = lab.all("operator", "10.5.0.20", port=443)
    assert (a.outcome, b.outcome) == ("unreachable", "reachable")


def test_a_forward_that_comes_out_at_a_proxy_can_be_followed() -> None:
    """A Ligolo listener or Chisel forward that relays the next pivot's proxy."""
    lab = branch_office()
    del lab.tunnels["t"]
    lab.net("far", "10.9.0.0/24")
    lab.host("deep", far="10.9.0.1")
    lab.host("target", far="10.9.0.7")
    lab.tunnel("relay", "operator", "pivot", "port_forward", to="127.0.0.1:1080", port=1080, listens="127.0.0.1")
    lab.tunnel("proxy", "pivot", "deep", port=1080, listens="127.0.0.1")
    [route] = lab.ask("operator", "target").routes
    assert tunnels(route) == ["relay", "proxy"]
    assert lab.outcome("operator", "db") == "unreachable"


def test_a_tunnel_of_unknown_kind_is_not_taken_to_carry_more_than_itself() -> None:
    lab = branch_office()
    del lab.tunnels["t"]
    lab.tunnel("o", "operator", "pivot", "other")
    assert lab.outcome("operator", "pivot") == "uncertain"
    found = lab.ask("operator", "db")
    assert (found.outcome, codes(found)) == ("unreachable", ["capability_unknown"])


@pytest.mark.parametrize(
    ("listens", "outcome"), [("0.0.0.0", "reachable"), ("127.0.0.1", "unreachable"), (None, "unreachable")]
)
def test_someone_elses_proxy_is_usable_only_if_it_listens_for_others(listens: str | None, outcome: str) -> None:
    lab = Lab()
    lab.net("lan", "192.168.1.0/24")
    lab.net("deep", "10.9.0.0/24")
    lab.host("operator", lan="192.168.1.2")
    lab.host("jump", lan="192.168.1.9")
    lab.host("exit", deep="10.9.0.1")
    lab.host("target", deep="10.9.0.5")
    lab.tunnel("p", "jump", "exit", port=1080, listens=listens)
    found = lab.ask("operator", "target")
    assert found.outcome == outcome
    if outcome == "unreachable":
        assert codes(found) == ["listener_local_only" if listens else "listener_unknown"]


# --- tunnels that are down, idle or not heard of --------------------------------------


def test_a_disconnected_tunnel_is_no_route_but_explains_the_dead_end() -> None:
    lab = branch_office()
    lab.tunnel("t", "operator", "pivot", state="disconnected")
    found = lab.ask("operator", "db")
    assert (found.outcome, found.routes, codes(found)) == ("unreachable", [], ["tunnel_disconnected"])
    [broken] = found.unavailable
    assert [bool(step.blocked) for step in broken.steps] == [True, False, False]
    assert lab.reach("operator")["db"] == "unreachable"


def test_a_disconnected_twin_is_shown_next_to_the_one_that_works() -> None:
    lab = branch_office()
    lab.tunnel("down", "operator", "pivot", state="disconnected")
    found = lab.ask("operator", "db")
    assert (found.outcome, found.reasons) == ("reachable", [])
    assert [tunnels(route) for route in found.unavailable] == [["down"]]


def test_a_forward_that_is_down_is_shown_as_down() -> None:
    lab = forwarding()
    lab.tunnel("f", "operator", "pivot", "port_forward", "disconnected", to="10.5.0.20:443", port=8443)
    found = lab.ask("operator", "db")
    assert found.outcome == "unreachable"
    assert "tunnel_disconnected" in codes(found)
    assert [route.port for route in found.unavailable if route.port] == ["tcp/443"]
    assert codes(lab.ask("operator", "db", port=443))[0] == "tunnel_disconnected"
    # Beside a proxy, only the forward itself is worth mentioning.
    lab.tunnel("t", "operator", "pivot")
    assert [route.port for route in lab.ask("operator", "db").unavailable] == ["tcp/443"]


@pytest.mark.parametrize(
    ("options", "doubt"),
    [
        ({"state": "unknown"}, "not known"),
        ({"state": "reachable"}, "nothing confirms"),
        ({"reported": ago(hours=30)}, "out of date"),
    ],
)
def test_a_tunnel_that_may_be_down_leaves_the_route_uncertain(options: dict, doubt: str) -> None:
    lab = branch_office()
    lab.tunnel("t", "operator", "pivot", **options)
    found = lab.ask("operator", "db")
    assert found.outcome == "uncertain"
    assert doubt in found.routes[0].steps[0].doubts[0]
    lab.tunnel("fresh", "operator", "pivot")
    assert tunnels(lab.ask("operator", "db").routes[0]) == ["fresh"]


def test_an_idle_ligolo_agent_does_not_carry_traffic_for_certain() -> None:
    lab = branch_office()
    del lab.tunnels["t"]
    lab.ligolo("l", "operator", "pivot", ("10.5.0.0/24", "internal"), state="reachable")
    assert lab.outcome("operator", "db") == "uncertain"


def test_an_address_last_seen_long_ago_leaves_the_route_uncertain() -> None:
    lab = branch_office()
    lab.host("old", seen=ago(days=3), internal="10.5.0.30")
    found = lab.ask("operator", "old")
    assert (found.outcome, found.routes[0].freshness) == ("uncertain", "stale")
    assert "has not been seen for a while" in found.routes[0].steps[-1].doubts[0]


def test_a_tunnel_that_needs_a_disconnected_one_is_doubted() -> None:
    lab = branch_office()
    lab.tunnel("carrier", "operator", "db", state="disconnected")
    lab.needs = {"t": ["middle"], "middle": ["carrier", "t"]}
    lab.tunnel("middle", "operator", "pivot")
    found = lab.ask("operator", "db")
    assert found.outcome == "uncertain"
    assert "which is disconnected" in found.routes[0].steps[0].doubts[0]


# --- routing tables: missing, wrong and assumed -------------------------------------------


def routed() -> Lab:
    lab = Lab()
    lab.net("lan", "192.168.1.0/24")
    lab.net("dmz", "10.7.0.0/24")
    lab.host("operator", lan="192.168.1.2")
    lab.host("router", lan="192.168.1.1", dmz="10.7.0.1")
    lab.host("web", dmz="10.7.0.80")
    return lab


def test_a_gateway_is_followed_and_its_part_is_named_as_an_assumption() -> None:
    lab = routed()
    assert lab.outcome("operator", "web") == "unreachable"
    lab.route("operator", "0.0.0.0/0", via="192.168.1.1")
    found = lab.ask("operator", "web")
    assert found.outcome == "reachable"
    step = found.routes[0].steps[0]
    assert (step.kind, step.to.id, step.network_id) == ("gateway", "router", "lan")
    assert "Assumes router forwards packets" in step.assumptions[0]


@pytest.mark.parametrize(
    ("route", "code"),
    [
        ({"via": "172.16.0.1"}, "gateway_not_on_link"),
        ({"via": "192.168.1.99"}, "gateway_unknown"),
        ({"dev": "tun9"}, "route_into_nothing"),
        ({"tunnel": "elsewhere"}, "route_misconfigured"),
        ({"tunnel": "single"}, "route_misconfigured"),
        ({"tunnel": "open"}, "route_misconfigured"),
    ],
)
def test_a_route_that_cannot_work_is_reported_as_such(route: dict, code: str) -> None:
    lab = routed()
    lab.tunnel("elsewhere", "web", "router")
    lab.tunnel("single", "operator", "router", "port_forward", to="127.0.0.1:22")
    lab.tunnel("open", "operator", None, "other", by=LIGOLO)
    lab.route("operator", "10.7.0.0/24", **route)
    found = lab.ask("operator", "dmz")
    assert found.outcome == "unreachable"
    assert code in codes(found)


def test_a_route_known_only_from_one_side_is_inferred() -> None:
    lab = Lab()
    lab.net("behind", "10.7.0.0/24")
    lab.host("operator")
    lab.host("agent")
    lab.host("web", behind="10.7.0.80")
    lab.ligolo("l", "operator", "agent", ("10.7.0.0/24", "behind"))
    found = lab.ask("operator", "web")
    assert (found.outcome, found.routes[0].basis) == ("uncertain", "inferred")
    assert "is not recorded" in found.routes[0].steps[1].doubts[0]


def test_a_route_to_part_of_a_network_reaches_part_of_it() -> None:
    lab = branch_office()
    del lab.tunnels["t"]
    lab.host("high", internal="10.5.0.200")
    lab.ligolo("l", "operator", "pivot", ("10.5.0.0/25", "internal"))
    found = lab.ask("operator", "internal")
    assert found.outcome == "partial"
    assert "only part" in found.routes[0].steps[0].restrictions[-1]
    assert lab.outcome("operator", "db") == "reachable"
    assert lab.outcome("operator", "high") == "unreachable"
    assert lab.outcome("operator", "10.5.0.201") == "unreachable"
    assert lab.outcome("operator", "10.5.0.21") == "uncertain"


def test_the_lower_metric_is_used_and_the_other_explained() -> None:
    lab = routed()
    lab.host("spare", lan="192.168.1.3")
    lab.route("operator", "10.7.0.0/24", via="192.168.1.3", metric=10)
    lab.route("operator", "10.7.0.0/24", via="192.168.1.1", metric=20)
    found = lab.ask("operator", "web")
    assert found.outcome == "unreachable"
    assert "route_shadowed" in codes(found)


def test_a_pivots_own_address_is_reached_by_a_route_that_covers_it() -> None:
    lab = branch_office()
    del lab.tunnels["t"]
    lab.ligolo("l", "operator", "pivot")
    assert lab.outcome("operator", "pivot") == "uncertain"
    lab.route("operator", "10.5.0.0/24", tunnel="l", network="internal")
    assert lab.outcome("operator", "pivot") == lab.outcome("operator", "10.5.0.1") == "reachable"


@pytest.mark.parametrize(
    ("destination", "said"),
    [("10.99.0.1", "No recorded network contains"), ("ghost", "No recorded host"), ("10.8.0.0/16", "No recorded network"),
     ("a b", "Enter a hostname"), ("10.0.0.0/99", "not a valid range")],
)  # fmt: skip
def test_a_destination_nothing_is_recorded_for(destination: str, said: str) -> None:
    trace = branch_office().engine().trace("host:operator", destination)
    assert trace.interpretations == []
    assert said in (trace.detail or "")


def test_what_is_missing_is_named() -> None:
    lab = branch_office()
    lab.host("lost")
    lab.host("loose")
    lab.iface("loose", None, "10.66.0.1")
    lab.net("island", "10.44.0.0/24")
    lab.host("alone", island="10.44.0.4")
    assert codes(lab.ask("operator", "lost")) == ["destination_not_located"]
    assert "the network it is on is not recorded" in lab.ask("operator", "10.66.0.1").summary
    assert codes(lab.ask("operator", "alone")) == ["no_way_into_network"]
    assert codes(lab.ask("lost", "db"))[0] == "source_isolated"


# --- evidence ---------------------------------------------------------------------------


def test_each_step_names_its_evidence_and_the_route_is_as_good_as_the_weakest() -> None:
    lab = Lab()
    lab.net("internal", "10.5.0.0/24")
    lab.host("operator")
    lab.host("pivot", seen=ago(hours=1), internal="10.5.0.1")
    lab.host("db", seen=ago(hours=2), internal="10.5.0.20")
    lab.ligolo("l", "operator", "pivot", ("10.5.0.0/24", "internal"))
    [route] = lab.ask("operator", "db").routes
    tunnel, attached, delivery = route.steps
    assert [(e.type, e.basis) for e in tunnel.evidence] == [("tunnel", "verified"), ("route", "reported")]
    assert [e.id for e in attached.evidence] == ["pivot@internal"]
    assert (delivery.basis, delivery.as_of) == ("reported", ago(hours=2))
    assert (route.basis, route.freshness, route.as_of) == ("reported", "current", ago(hours=2))


def test_verification_wears_off_and_an_operators_word_is_not_verification() -> None:
    lab = branch_office()
    basis = lambda: lab.ask("operator", "pivot").routes[0].basis.value  # noqa: E731
    assert basis() == "configured"
    lab.tunnel("t", "operator", "pivot", verified=ago(seconds=20))
    assert basis() == "verified"
    lab.tunnel("t", "operator", "pivot", verified=ago(minutes=30), reported=ago(minutes=30))
    assert basis() == "reported"
    assert lab.ask("operator", "pivot").routes[0].freshness == "ageing"
    # The operator has reported since the tool last looked.
    lab.tunnel("t", "operator", "pivot", verified=ago(minutes=2), reported=ago(minutes=1))
    assert basis() == "configured"
    lab.tunnel("t", "operator", "pivot", state="unknown", reported=None)
    assert basis() == "unknown"


# --- host to host, and weak points ----------------------------------------------------------


def chain(*pairs: str) -> Lab:
    lab = Lab()
    for name in sorted({letter for pair in pairs for letter in pair[:2]}):
        lab.host(name)
    for pair in pairs:
        lab.tunnel(pair, pair[0], pair[1])
    return lab


def weak(lab: Lab, *targets: str) -> tuple[dict, dict, list]:
    found = lab.engine().weak_points("a", list(targets))
    return (
        {h.host_id: h.affected_destination_host_ids for h in found.single_point_of_failure_hosts},
        {t.tunnel_id: t.affected_destination_host_ids for t in found.single_point_of_failure_tunnels},
        found.already_unreachable_destination_host_ids,
    )


def test_every_link_of_a_chain_is_a_weak_point() -> None:
    assert weak(chain("ab", "bc", "cd"), "d") == ({"b": ["d"], "c": ["d"]}, {"ab": ["d"], "bc": ["d"], "cd": ["d"]}, [])


def test_two_ways_round_leave_no_weak_point() -> None:
    assert weak(chain("ab", "bd", "ac", "cd"), "d") == ({}, {}, [])


def test_parallel_tunnels_back_each_other_up_but_their_pivot_does_not() -> None:
    assert weak(chain("ab", "ab2", "bc"), "c") == ({"b": ["c"]}, {"bc": ["c"]}, [])


def test_a_destination_is_not_its_own_weak_point() -> None:
    assert weak(chain("ab", "bc"), "b", "c")[0] == {"b": ["c"]}


def test_a_destination_that_was_never_reachable_is_kept_apart() -> None:
    lab = chain("ab")
    lab.host("z")
    assert weak(lab, "z", "b") == ({}, {"ab": ["b"]}, ["z"])


def test_a_pivot_is_the_weak_point_of_the_network_behind_it() -> None:
    lab = branch_office()
    found = lab.engine().weak_points("operator", ["db"])
    assert [h.host_id for h in found.single_point_of_failure_hosts] == ["pivot"]
    lab.host("other", internal="10.5.0.2")
    lab.tunnel("u", "operator", "other")
    assert lab.engine().weak_points("operator", ["db"]).single_point_of_failure_hosts == []


def test_hops_from_host_to_host() -> None:
    [first] = branch_office().engine().host_routes("operator", "db", 5)
    assert first.nodes == ["operator", "pivot", "db"]
    assert [(h.tunnel_id, h.network_id, h.state) for h in first.hops] == [("t", None, "connected"), (None, "internal", None)]
    assert first.total_cost == pytest.approx(sum(h.cost for h in first.hops))


def test_a_host_reaches_itself_in_no_steps() -> None:
    lab = chain("ab")
    assert lab.ask("a", "a").routes[0].steps == []
    [route] = lab.engine().host_routes("a", "a", 5)
    assert (route.nodes, route.hops, route.total_cost) == (["a"], [], 0)
    assert lab.engine().reachable_hosts("b") == ["b"]


def test_a_cycle_of_tunnels_ends() -> None:
    assert chain("ab", "bc", "ca").engine().reachable_hosts("a") == ["a", "b", "c"]


def test_reach_agrees_with_asking_one_at_a_time() -> None:
    lab = branches()
    lab.ligolo("a", "operator", "pivot-a", ("10.5.0.0/25", "A"))
    lab.tunnel("f", "operator", "pivot-b", "port_forward", to="10.5.0.20:443", port=8443)
    lab.tunnel("s", "pivot-a", "files-a", state="unknown")
    reach = lab.reach("operator")
    assert reach == {name: lab.outcome("operator", name) for name in reach}
