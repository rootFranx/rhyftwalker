"""What a review of the first network-aware route engine found: routes that could
not work, and routes that were missed. The numbers are those of its findings.
"""
import pytest

from app.schemas.route import ExplainedRoute
from tests.lab import Lab, ago, branch_office, codes, hosts, tunnels

# --- 1. one transport protocol, all the way ----------------------------------------


def dns_behind_socks() -> Lab:
    """operator =socks=> pivot, where a UDP forward leads to a resolver."""
    lab = Lab()
    lab.host("operator")
    lab.host("pivot")
    lab.host("dns")
    lab.tunnel("s", "operator", "pivot", port=1080)
    lab.tunnel("u", "pivot", "dns", "port_forward", to="127.0.0.1:53/udp", port=5353)
    return lab


@pytest.mark.parametrize("question", [{}, {"port": 53, "protocol": "udp"}])
def test_a_udp_forward_behind_a_socks_hop_is_no_route(question: dict) -> None:
    lab = dns_behind_socks()
    found = lab.ask("operator", "dns", **question)
    assert (found.outcome, found.routes) == ("unreachable", [])
    assert codes(found) == ["tcp_only"]
    assert lab.reach("operator")["dns"] == "unreachable"
    # The forward itself works, for whoever can send it UDP.
    assert lab.outcome("pivot", "dns", port=53, protocol="udp") == "reachable"


def test_a_tcp_forward_behind_a_socks_hop_still_works() -> None:
    lab = dns_behind_socks()
    lab.tunnel("t", "pivot", "dns", "port_forward", to="127.0.0.1:53", port=5354)
    assert lab.outcome("operator", "dns", port=53) == "reachable"
    assert [route.port for route in lab.ask("operator", "dns").routes] == ["tcp/53"]


def test_protocols_are_followed_over_several_hops() -> None:
    lab = Lab()
    lab.net("mid", "10.2.0.0/24")
    lab.net("far", "10.3.0.0/24")
    lab.host("operator")
    lab.host("edge", mid="10.2.0.1")
    lab.host("jump", mid="10.2.0.2")
    lab.host("exit", far="10.3.0.1")
    lab.host("dns", far="10.3.0.53")
    # Routed traffic can be UDP, and so can the forward it comes to.
    lab.ligolo("l", "operator", "edge", ("10.2.0.0/24", "mid"))
    lab.tunnel("u", "jump", "exit", "port_forward", to="10.3.0.53:53/udp", port=53, listens="0.0.0.0")
    assert lab.outcome("operator", "dns", port=53, protocol="udp") == "reachable"
    assert lab.outcome("operator", "dns", port=53) == "unreachable"
    # The same forward, with a proxy in front of it instead.
    lab.tunnels.pop("l")
    lab.entries.clear()
    lab.tunnel("s", "operator", "edge", port=1080)
    assert lab.outcome("operator", "dns", port=53, protocol="udp") == "unreachable"
    assert lab.outcome("operator", "dns") == lab.reach("operator")["dns"] == "unreachable"


def test_a_forward_whose_two_ends_disagree_on_the_protocol_is_not_used() -> None:
    lab = Lab()
    lab.host("operator")
    lab.host("pivot")
    lab.tunnel("f", "operator", "pivot", "port_forward", to="127.0.0.1:53/udp", port=53, protocol="tcp")
    found = lab.ask("operator", "pivot")
    assert (found.outcome, codes(found)[0]) == ("unreachable", "protocol_conflict")


# --- 2. from one tunnel into the next --------------------------------------------------


def relay(to: str, listens: str | None, protocol: str | None = None) -> Lab:
    """A forward that comes out on the pivot, where another tunnel may listen."""
    lab = Lab()
    lab.net("mid", "10.8.0.0/24")
    lab.net("deep", "10.9.0.0/24")
    lab.host("operator")
    lab.host("pivot", mid="10.8.0.2")
    lab.host("exit", deep="10.9.0.1")
    lab.host("target", deep="10.9.0.5")
    lab.tunnel("f", "operator", "pivot", "port_forward", to=to, port=9999)
    lab.tunnel("s", "pivot", "exit", port=1080, listens=listens, protocol=protocol)
    return lab


@pytest.mark.parametrize(
    ("to", "listens", "outcome"),
    [
        ("127.0.0.1:1080", "127.0.0.1", "reachable"),
        ("localhost:1080", "127.0.0.1", "reachable"),
        ("127.0.0.1:1080", "0.0.0.0", "reachable"),
        ("10.8.0.2:1080", "10.8.0.2", "reachable"),
        ("10.8.0.2:1080", "0.0.0.0", "reachable"),
        # Nobody said where it listens. A proxy on its own machine is likely, not certain.
        ("127.0.0.1:1080", None, "uncertain"),
        ("127.0.0.1:1080/udp", "127.0.0.1", "unreachable"),
        ("127.0.0.1:1080/udp", "0.0.0.0", "unreachable"),
        ("127.0.0.1:1081", "127.0.0.1", "unreachable"),
        ("127.0.0.1:1080", "10.8.0.2", "unreachable"),
        ("127.0.0.1:1080", "127.0.0.2", "unreachable"),
        ("[::1]:1080", "127.0.0.1", "unreachable"),
        ("10.8.0.2:1080", "127.0.0.1", "unreachable"),
        ("10.8.0.2:1080", None, "unreachable"),
    ],
)
def test_a_chain_needs_the_next_listener_to_accept_it(to: str, listens: str | None, outcome: str) -> None:
    lab = relay(to, listens)
    assert lab.outcome("operator", "target") == lab.reach("operator")["target"] == outcome


def test_udp_can_be_chained_into_udp() -> None:
    lab = relay("127.0.0.1:5353/udp", "127.0.0.1")
    lab.tunnel("u", "pivot", "exit", "port_forward", to="10.9.0.5:53/udp", port=5353, listens="127.0.0.1")
    assert lab.outcome("operator", "target", port=53, protocol="udp") == "reachable"
    lab.tunnel("u", "pivot", "exit", "port_forward", to="10.9.0.5:53", port=5353, listens="127.0.0.1")
    assert lab.outcome("operator", "target") == "unreachable"


# --- 3. which address a listener is on ---------------------------------------------------


def two_faced(listens: str | None) -> Lab:
    """A proxy on a machine with two networks. The operator is only on the first."""
    lab = Lab()
    lab.net("lan", "10.1.0.0/24")
    lab.net("mgmt", "10.8.0.0/24")
    lab.net("deep", "10.9.0.0/24")
    lab.host("operator", lan="10.1.0.1")
    lab.host("server", lan="10.1.0.2", mgmt="10.8.0.2")
    lab.host("exit", deep="10.9.0.1")
    lab.host("target", deep="10.9.0.5")
    lab.tunnel("s", "server", "exit", port=1080, listens=listens)
    return lab


@pytest.mark.parametrize(
    ("listens", "outcome", "said"),
    [
        ("10.1.0.2", "reachable", None),
        ("0.0.0.0", "reachable", None),
        ("::", "reachable", None),
        ("10.8.0.2", "unreachable", "listener_elsewhere"),
        ("::1", "unreachable", "listener_local_only"),
        # Not an address the record of that machine knows.
        ("10.77.0.1", "uncertain", None),
        ("proxy.internal", "uncertain", None),
    ],
)
def test_a_listener_is_only_open_where_it_listens(listens: str, outcome: str, said: str | None) -> None:
    lab = two_faced(listens)
    found = lab.ask("operator", "target")
    assert found.outcome == lab.reach("operator")["target"] == outcome
    assert (codes(found) or [None])[0] == said
    # The machine itself is reached either way.
    assert lab.outcome("operator", "server") == "reachable"


def test_a_recorded_path_to_the_listener_address_opens_it() -> None:
    lab = two_faced("10.8.0.2")
    lab.route("operator", "10.8.0.0/24", via="10.1.0.2", network="mgmt")
    found = lab.ask("operator", "target")
    assert (found.outcome, tunnels(found.routes[0])) == ("reachable", ["s"])


def test_an_ipv4_listener_is_not_open_on_ipv6() -> None:
    lab = two_faced("0.0.0.0")
    lab.interfaces = [i for i in lab.interfaces if i.network != "lan"]
    lab.net("lan", "fd00::/64")
    lab.iface("operator", "lan", "fd00::1")
    lab.iface("server", "lan", "fd00::2")
    assert (lab.outcome("operator", "server"), lab.outcome("operator", "target")) == ("reachable", "unreachable")


# --- 4. all of a network, or part of it ------------------------------------------------------


def nested() -> Lab:
    """A /16 behind one pivot, of which the operator sends a /24 to another."""
    lab = Lab()
    lab.net("wide", "10.5.0.0/16")
    lab.net("narrow", "10.5.0.0/24")
    lab.host("operator")
    lab.host("p-wide", wide="10.5.9.1")
    lab.host("p-narrow", narrow="10.5.0.1")
    lab.host("hidden", wide="10.5.0.9")
    lab.host("plain", wide="10.5.7.7")
    lab.ligolo("w", "operator", "p-wide", ("10.5.0.0/16", "wide"))
    lab.ligolo("n", "operator", "p-narrow", ("10.5.0.0/24", "narrow"))
    return lab


def test_a_network_with_a_part_routed_elsewhere_is_only_partly_reached() -> None:
    lab = nested()
    found = lab.ask("operator", "wide")
    reach = lab.reach("operator")
    assert found.outcome == found.routes[0].outcome == reach["wide"] == "partial"
    assert "10.5.0.0/24" in found.summary
    # What the hosts say is what the network says.
    assert (reach["hidden"], reach["plain"], reach["narrow"]) == ("unreachable", "reachable", "reachable")
    assert (lab.outcome("operator", "hidden"), lab.outcome("operator", "plain")) == ("unreachable", "reachable")


def test_a_network_reached_in_parts_that_add_up_is_reached() -> None:
    lab = nested()
    lab.host("p-second", wide="10.5.9.2")
    lab.entries = [e for e in lab.entries if e.tunnel != "n"]
    lab.ligolo("n2", "operator", "p-second", ("10.5.0.0/24", "wide"))
    assert lab.outcome("operator", "wide") == lab.reach("operator")["wide"] == "reachable"
    assert lab.outcome("operator", "hidden") == "reachable"
    lab.tunnels["n2"].state = type(lab.tunnels["n2"].state).UNKNOWN
    assert lab.outcome("operator", "wide") == lab.reach("operator")["wide"] == "uncertain"


def test_someone_on_a_network_who_routes_part_of_it_away_reaches_part_of_it() -> None:
    lab = Lab()
    lab.net("lan", "10.1.0.0/24")
    lab.host("operator", lan="10.1.0.1")
    lab.host("low", lan="10.1.0.9")
    lab.host("high", lan="10.1.0.200")
    assert lab.outcome("operator", "lan") == "reachable"
    lab.route("operator", "10.1.0.128/25", dev="old-tunnel")
    reach = lab.reach("operator")
    assert (reach["lan"], reach["low"], reach["high"]) == ("partial", "reachable", "unreachable")
    assert lab.outcome("operator", "lan") == "partial"


# --- 6. the protocol before the limit -----------------------------------------------------------


def test_a_route_for_udp_is_found_behind_any_number_that_only_carry_tcp() -> None:
    lab = branch_office()
    for n in range(8):
        lab.tunnel(f"s{n}", "operator", "pivot", port=1090 + n)
    lab.host("other", internal="10.5.0.2")
    lab.ligolo("l", "operator", "other", ("10.5.0.0/24", "internal"), state="reachable")
    found = lab.ask("operator", "db", port=53, protocol="udp", count=5)
    assert found.outcome == "uncertain"
    assert [tunnels(route) for route in found.routes] == [["l"]]
    assert "Every route" not in found.summary
    # Without the protocol all of them are there, and five are shown.
    assert len(lab.ask("operator", "db", count=5).routes) == 5


# --- 7. passing a host twice --------------------------------------------------------------------------


def there_and_back() -> Lab:
    """The gateway passes packets to a proxy that comes back out on the gateway itself."""
    lab = Lab()
    lab.net("lan", "10.1.0.0/24")
    lab.net("inner", "10.9.0.0/24")
    lab.net("secret", "10.77.0.0/24")
    lab.host("operator", lan="10.1.0.1")
    lab.host("gateway", lan="10.1.0.2", inner="10.9.0.1", secret="10.77.0.1")
    lab.host("server", inner="10.9.0.8")
    lab.host("vault", secret="10.77.0.5")
    lab.route("operator", "10.9.0.0/24", via="10.1.0.2", network="inner")
    lab.tunnel("back", "server", "gateway", port=1080, listens="0.0.0.0")
    return lab


def test_a_host_passed_through_can_be_used_later_on() -> None:
    lab = there_and_back()
    found = lab.ask("operator", "vault")
    assert found.outcome == lab.reach("operator")["vault"] == "reachable"
    assert hosts(found.routes[0]) == ["operator", "gateway", "server", "gateway", "vault"]
    engine = lab.engine()
    assert "vault" in engine.reachable_hosts("operator")
    assert len(engine.host_routes("operator", "vault", 5)) == 1
    lost = engine.weak_points("operator", ["vault"])
    assert [h.host_id for h in lost.single_point_of_failure_hosts] == ["gateway", "server"]


def test_going_round_in_a_circle_is_no_route() -> None:
    lab = branch_office()
    lab.tunnel("back", "pivot", "operator")
    lab.tunnel("loop", "db", "pivot", listens="0.0.0.0", port=1080)
    lab.tunnel("deep", "pivot", "db")
    lab.host("other", internal="10.5.0.30")
    for target in ("db", "other", "pivot"):
        routes = lab.ask("operator", target, count=20).routes
        assert routes
        for route in routes:
            # Whoever can already open connections from a host gains nothing by coming back to it.
            assert hosts(route).count("operator") == 1
            assert hosts(route).count("pivot") == 1


# --- 8. certain before doubtful --------------------------------------------------------------------------


def test_a_certain_route_comes_before_a_shorter_doubtful_one() -> None:
    lab = Lab()
    nets = ["a", "b", "c", "z"]
    for n, name in enumerate(nets):
        lab.net(name, f"10.{n + 1}.0.0/24")
    lab.host("operator", a="10.1.0.1")
    lab.host("g1", a="10.1.0.2", b="10.2.0.1")
    lab.host("g2", b="10.2.0.2", c="10.3.0.1")
    lab.host("g3", c="10.3.0.2", z="10.4.0.1")
    lab.host("target", z="10.4.0.5")
    for host, gateway in (("operator", "10.1.0.2"), ("g1", "10.2.0.2"), ("g2", "10.3.0.2")):
        lab.route(host, "10.4.0.0/24", via=gateway)
    lab.iface("target", "a", "10.1.0.77", seen=ago(days=3))
    found = lab.ask("operator", "target")
    assert [route.outcome for route in found.routes] == ["reachable", "uncertain"]
    assert found.outcome == lab.reach("operator")["target"] == "reachable"
    costs = [route.total_cost for route in lab.engine().host_routes("operator", "target", 5)]
    assert costs == sorted(costs)


def test_a_certain_forward_to_the_port_asked_for_beats_a_doubtful_way_to_the_host() -> None:
    lab = branch_office()
    lab.tunnel("t", "operator", "pivot", state="unknown", port=1080)
    lab.tunnel("f", "operator", "pivot", "port_forward", to="10.5.0.20:443", port=8443)
    asked = lab.ask("operator", "db", port=443)
    assert (asked.outcome, tunnels(asked.routes[0])) == ("reachable", ["f"])
    # For the host as a whole, one port is not an answer.
    assert lab.outcome("operator", "db") == lab.reach("operator")["db"] == "uncertain"


def test_an_old_address_does_not_spoil_a_current_one_on_the_same_network() -> None:
    lab = branch_office()
    lab.iface("db", "internal", "10.5.0.99", seen=ago(days=3))
    assert lab.outcome("operator", "db") == "reachable"


def test_a_single_port_over_a_tunnel_that_may_be_down_is_not_certain() -> None:
    lab = branch_office()
    del lab.tunnels["t"]
    lab.tunnel("f", "operator", "pivot", "port_forward", state="unknown", to="10.5.0.20:443", port=8443)
    item = next(h for h in lab.engine().reach("host:operator").hosts if h.id == "db")
    assert (item.outcome, item.certain) == ("port_only", False)
    lab.tunnel("f2", "operator", "pivot", "port_forward", to="10.5.0.20:443", port=8444)
    item = next(h for h in lab.engine().reach("host:operator").hosts if h.id == "db")
    assert (item.outcome, item.certain, item.ports) == ("port_only", True, ["tcp/443"])


# --- found by comparing with an independent packet simulator -------------------------------------------


def test_an_old_address_of_the_sender_does_not_spoil_its_current_one() -> None:
    lab = Lab()
    lab.net("lan", "10.1.0.0/24")
    lab.host("operator", seen=ago(days=3), lan="10.1.0.1")
    lab.iface("operator", "lan", "10.1.0.2")
    lab.host("other", lan="10.1.0.9")
    assert lab.outcome("operator", "other") == lab.outcome("operator", "lan") == "reachable"


def test_a_route_ends_where_it_first_gets_to_its_destination() -> None:
    lab = Lab()
    lab.net("lan", "10.1.0.0/24")
    lab.host("operator", lan="10.1.0.1")
    lab.host("server", lan="10.1.0.2")
    lab.host("exit", lan="10.1.0.3")
    lab.tunnel("s", "server", "exit", port=1080, listens="0.0.0.0")
    # Through the server's own proxy and back over the same network is no other way to it.
    [route] = lab.ask("operator", "server", count=20).routes
    assert hosts(route) == ["operator", "server"]


def test_a_route_does_not_lead_back_through_where_it_started() -> None:
    lab = Lab()
    lab.net("lan", "10.1.0.0/24")
    lab.host("operator", lan="10.1.0.1")
    lab.host("server", lan="10.1.0.2")
    lab.host("exit")
    lab.host("target", lan="10.1.0.9")
    lab.tunnel("s", "server", "exit", port=1080, listens="0.0.0.0")
    lab.tunnel("back", "exit", "operator")
    lab.route("exit", "10.1.0.0/24", tunnel="back", network="lan")
    [route] = lab.ask("operator", "target", count=20).routes
    assert hosts(route) == ["operator", "target"]


def test_a_chain_that_ends_at_an_unrecorded_port_does_not_show_an_earlier_one() -> None:
    lab = relay("127.0.0.1:1080", "127.0.0.1")
    lab.tunnel("s", "pivot", "exit", "port_forward", port=1080, listens="127.0.0.1")
    found = lab.ask("operator", "exit")
    assert [route.port for route in found.routes] == ["a port nobody recorded"]


def test_a_route_into_a_socks_tunnel_carries_tcp_only_too() -> None:
    lab = branch_office()
    lab.route("operator", "10.5.0.0/24", tunnel="t", network="internal", dev="tun0")
    assert lab.outcome("operator", "db", port=53) == "reachable"
    found = lab.ask("operator", "db", port=53, protocol="udp")
    assert (found.outcome, codes(found)[0]) == ("unreachable", "tcp_only")
    lab.tunnel("u", "pivot", "db", "port_forward", to="127.0.0.1:53/udp", port=53, listens="0.0.0.0")
    lab.host("resolver")
    lab.tunnel("r", "db", "resolver", "port_forward", to="127.0.0.1:53/udp", port=53, listens="0.0.0.0")
    assert lab.outcome("operator", "resolver") == "unreachable"


def test_an_address_follows_the_narrowest_route_and_no_wider_one() -> None:
    lab = Lab()
    lab.net("wide", "10.1.0.0/16")
    lab.host("operator")
    lab.host("exit", wide="10.1.0.1")
    lab.host("other")
    lab.ligolo("w", "operator", "exit", ("10.1.0.0/25", "wide"))
    assert lab.outcome("operator", "10.1.0.1") == lab.outcome("operator", "exit") == "reachable"
    lab.ligolo("n", "operator", "other", ("10.1.0.0/26", None))
    [found] = lab.all("operator", "10.1.0.1")
    assert found.outcome == "unreachable"


def test_a_pivot_answers_at_its_own_address_whatever_its_table_says() -> None:
    lab = Lab()
    lab.net("a", "10.1.0.0/24")
    lab.host("operator")
    lab.host("pivot", a="10.1.0.3")
    lab.ligolo("t", "operator", "pivot", ("10.1.0.0/25", None))
    lab.route("pivot", "10.1.0.0/25", dev="gone")
    assert lab.outcome("operator", "pivot", port=53, protocol="udp") == "reachable"


def test_a_gateway_on_one_of_two_equal_networks_is_not_certain() -> None:
    lab = Lab()
    lab.net("one", "10.1.0.0/24")
    lab.net("two", "10.1.0.0/24")
    lab.net("far", "10.9.0.0/24")
    lab.host("operator", one="10.1.0.4", two="10.1.0.4")
    lab.host("gateway", two="10.1.0.1", far="10.9.0.1")
    lab.host("target", far="10.9.0.5")
    lab.route("operator", "10.9.0.0/24", via="10.1.0.1", network="far")
    found = lab.ask("operator", "target")
    assert found.outcome == lab.reach("operator")["target"] == "uncertain"
    assert any("2 networks" in doubt for doubt in found.routes[0].steps[0].doubts)


def test_an_out_of_date_address_of_a_pivot_is_not_certain() -> None:
    lab = Lab()
    lab.net("far", "10.9.0.0/24")
    lab.host("operator")
    lab.host("pivot", seen=ago(days=3), far="10.9.0.1")
    lab.ligolo("t", "operator", "pivot", ("10.9.0.0/24", "far"))
    assert lab.outcome("operator", "pivot") == lab.outcome("operator", "10.9.0.1") == lab.reach("operator")["pivot"] == "uncertain"


def test_an_address_recorded_twice_for_one_host_is_one_answer() -> None:
    lab = Lab()
    lab.net("lan", "10.1.0.0/24")
    lab.host("operator", lan="10.1.0.1")
    lab.host("server", seen=ago(days=3), lan="10.1.0.2")
    lab.iface("server", "lan", "10.1.0.2")
    [found] = lab.all("operator", "10.1.0.2")
    assert found.outcome == "reachable"


def test_a_single_port_of_a_host_that_was_already_reached_is_no_other_route() -> None:
    lab = Lab()
    lab.net("lan", "10.1.0.0/24")
    lab.host("operator", lan="10.1.0.1")
    lab.host("server", lan="10.1.0.2")
    lab.host("exit", lan="10.1.0.3")
    lab.tunnel("f", "server", "exit", "port_forward", to="10.1.0.2:443", port=8443, listens="0.0.0.0")
    [route] = lab.ask("operator", "server", count=20).routes
    assert hosts(route) == ["operator", "server"]


def test_a_forwarded_port_is_found_on_a_pivot_whose_table_points_elsewhere() -> None:
    lab = Lab()
    lab.net("wide", "10.1.0.0/16")
    lab.net("narrow", "10.1.0.0/24")
    lab.host("operator")
    lab.host("relay")
    lab.host("server", wide="10.1.0.130", narrow="10.1.0.4")
    lab.ligolo("t", "relay", "server", ("10.1.0.0/16", "wide"))
    lab.tunnel("f", "operator", "relay", "port_forward", to="10.1.0.130:443", port=8443)
    assert lab.outcome("operator", "server", port=443) == "reachable"
    assert lab.outcome("operator", "server") == lab.reach("operator")["server"] == "port_only"
    [on_wide] = [m for m in lab.all("operator", "10.1.0.130") if m.host_id]
    assert (on_wide.network_id, on_wide.outcome) == ("wide", "port_only")


def test_starting_from_a_network_uses_the_current_address_of_a_host() -> None:
    lab = Lab()
    lab.net("lan", "10.1.0.0/24")
    lab.host("pivot", seen=ago(days=3), lan="10.1.0.1")
    lab.iface("pivot", "lan", "10.1.0.2")
    lab.host("target")
    lab.tunnel("s", "pivot", "target")
    assert lab.outcome("network:lan", "target") == lab.reach("network:lan")["target"] == "reachable"


def test_a_gateway_recorded_twice_is_as_good_as_its_current_record() -> None:
    lab = Lab()
    lab.net("lan", "10.1.0.0/24")
    lab.net("far", "10.9.0.0/24")
    lab.host("operator", lan="10.1.0.4")
    lab.host("gateway", lan="10.1.0.1", far="10.9.0.1")
    lab.iface("gateway", "lan", "10.1.0.1", seen=ago(days=3))
    lab.host("target", far="10.9.0.5")
    lab.route("operator", "10.9.0.0/24", via="10.1.0.1", network="far")
    assert lab.outcome("operator", "target") == "reachable"


# --- equal entries for a part of a network ---------------------------------------------------------------


def split_office(*, wide: bool = False, metrics: tuple[int | None, int | None] = (None, None)) -> Lab:
    """The operator sends the lower half of a network to two gateways. What the second leads to is unknown."""
    lab = Lab()
    lab.net("home", "10.3.0.0/24")
    lab.net("office", "10.1.0.0/24")
    lab.host("operator", home="10.3.0.5")
    lab.host("low", office="10.1.0.9")
    lab.host("high", office="10.1.0.200")
    lab.route("operator", "10.1.0.0/25", via="10.3.0.1", network="office", metric=metrics[0])
    lab.route("operator", "10.1.0.0/25", via="10.3.0.9", metric=metrics[1])
    if wide:
        lab.route("operator", "10.1.0.0/24", via="10.3.0.2", network="office")
    return lab


EQUAL_HALF = (
    "operator has 2 equal ways to send 10.1.0.0/25: its route 10.1.0.0/25 via 10.3.0.1 and "
    "its route 10.1.0.0/25 via 10.3.0.9. Which one it uses is not recorded."
)


def doubts(route: ExplainedRoute) -> list[str]:
    return [doubt for step in route.steps for doubt in step.doubts]


def test_a_route_to_a_part_of_a_network_names_the_equal_entries_for_it() -> None:
    lab = split_office()
    found = lab.ask("operator", "office")
    [route] = found.routes
    assert doubts(route) == [EQUAL_HALF]
    assert found.outcome == route.outcome == lab.reach("operator")["office"] == "uncertain"
    # Still said to be a part only, and to which.
    assert any("Covers only part of the network" in said for step in route.steps for said in step.restrictions)


def test_equal_entries_are_said_in_the_same_words_for_a_host_in_that_part() -> None:
    lab = split_office()
    reach = lab.reach("operator")
    found = lab.ask("operator", "low")
    assert doubts(found.routes[0]) == [EQUAL_HALF.replace("send 10.1.0.0/25", "send 10.1.0.9")]
    assert found.outcome == reach["low"] == "uncertain"
    assert lab.outcome("operator", "high") == reach["high"] == "unreachable"


def test_equal_entries_for_a_part_leave_the_rest_of_the_network_alone() -> None:
    lab = split_office(wide=True)
    found, reach = lab.ask("operator", "office"), lab.reach("operator")
    assert found.outcome == reach["office"] == "uncertain"
    certain, doubtful = found.routes
    assert doubts(certain) == [] and certain.steps[0].route_id == "operator>10.1.0.0/24>10.3.0.2"
    assert doubts(doubtful) == [EQUAL_HALF]
    assert (reach["low"], reach["high"]) == ("uncertain", "reachable")
    assert doubts(lab.ask("operator", "high").routes[0]) == []


@pytest.mark.parametrize(("metrics", "outcome"), [((10, 20), "partial"), ((20, 10), "unreachable")])
def test_a_metric_that_decides_for_a_part_leaves_no_doubt(metrics: tuple[int, int], outcome: str) -> None:
    lab = split_office(metrics=metrics)
    found = lab.ask("operator", "office")
    assert found.outcome == lab.reach("operator")["office"] == outcome
    assert [doubts(route) for route in found.routes] == ([[]] if outcome == "partial" else [])


def test_entries_for_different_parts_do_not_compete() -> None:
    lab = split_office()
    lab.entries.pop()
    lab.route("operator", "10.1.0.128/25", via="10.3.0.9", network="office")
    found = lab.ask("operator", "office")
    assert found.outcome == lab.reach("operator")["office"] == "reachable"
    assert [doubts(route) for route in found.routes] == [[], []]


def test_equal_entries_for_a_part_that_both_lead_there_are_two_routes_in_doubt() -> None:
    lab = split_office()
    lab.entries.pop()
    lab.route("operator", "10.1.0.0/25", via="10.3.0.9", network="office")
    found = lab.ask("operator", "office")
    assert len(found.routes) == 2
    assert [doubts(route) for route in found.routes] == [[EQUAL_HALF], [EQUAL_HALF]]
    assert found.outcome == lab.reach("operator")["office"] == "uncertain"


def test_equal_entries_for_a_part_are_noticed_further_along() -> None:
    lab = split_office()
    lab.host("start", home="10.3.0.77")
    lab.tunnel("s", "start", "operator", port=1080)
    [route] = [r for r in lab.ask("start", "office").routes if "s" in tunnels(r)]
    assert doubts(route) == [EQUAL_HALF]
    assert lab.outcome("start", "office") == lab.reach("start")["office"] == "uncertain"
