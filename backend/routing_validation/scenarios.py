"""Small networks with answers worked out by hand.

They hold the simulator to something other than the engine. `before` is what the
first version of network-aware routing said, so the faults that its review found
stay known to be found.
"""
import ipaddress
from dataclasses import dataclass
from typing import Optional

from routing_validation.expected import Expected
from routing_validation.records import Entry, Interface, Records, Tunnel

#: The version of the engine that `before` comes from.
OLD_ENGINE = "the first version"


@dataclass
class Scenario:
    name: str
    #: Number in the review of the first version. None for one found by the simulator, or never wrong.
    finding: Optional[int]
    records: Records
    source: str
    destination: str
    answer: str
    before: str
    port: Optional[int] = None
    protocol: str = "tcp"

    @property
    def options(self) -> dict[str, object]:
        return {"port": self.port, "protocol": self.protocol} if self.port else {}

    def simulated(self) -> str:
        """What the simulator answers."""
        kind, _, id_ = self.source.partition(":")
        expected = Expected(self.records, network=id_) if kind == "network" else Expected(self.records, host=id_)
        place, _, goal = self.destination.rpartition(":")
        if place == "host":
            return expected.host(goal, self.port, self.protocol)
        if place == "network":
            return expected.network(goal)
        # An address that one recorded interface has.
        [held] = [i for i in self.records.interfaces if i.address == goal]
        return expected.address(ipaddress.ip_address(goal), held.network, held.host)


def network(hosts: str, networks: dict[str, str], addresses: dict[str, str], tunnels: list[Tunnel], entries: Optional[list[Entry]] = None) -> Records:
    """`addresses` maps "host network" to an address. A "?" after it means it is out of date."""
    interfaces = []
    for place, address in addresses.items():
        host, where = place.split()
        interfaces.append(Interface(f"{host}-{where}", host, where, address.rstrip("?"), f"if-{where}", address.endswith("?")))
    return Records({name: name for name in hosts.split()}, networks, interfaces, tunnels, entries or [])


def ligolo(id_: str, source: str, target: str, **more: str) -> Tunnel:
    return Tunnel(id_, source, target, "other", "ligolo", by_tool=True, **more)  # type: ignore[arg-type]


def forward(id_: str, source: str, target: str, leads_to: str, port: int, listens: Optional[str] = None, protocol: str = "tcp") -> Tunnel:
    return Tunnel(id_, source, target, "port_forward", leads_to=leads_to, port=port, listens=listens, protocol=protocol)


def socks(id_: str, source: str, target: str, listens: Optional[str] = None, **more: str) -> Tunnel:
    return Tunnel(id_, source, target, port=1080, protocol="tcp", listens=listens, **more)  # type: ignore[arg-type]


DEEP = {"deep": "10.9.0.0/24"}
INSIDE = {"exit deep": "10.9.0.1", "target deep": "10.9.0.5"}
NESTED = network(
    "me wide-exit narrow-exit hidden plain", {"wide": "10.5.0.0/16", "narrow": "10.5.0.0/24"},
    {"wide-exit wide": "10.5.9.1", "narrow-exit narrow": "10.5.0.1", "hidden wide": "10.5.0.9", "plain wide": "10.5.7.7"},
    [ligolo("w", "me", "wide-exit"), ligolo("n", "me", "narrow-exit")],
    [Entry("rw", "me", "10.5.0.0/16", tunnel="w", network="wide"), Entry("rn", "me", "10.5.0.0/24", tunnel="n", network="narrow")],
)  # fmt: skip
UDP_BEHIND_SOCKS = network("me pivot dns", {}, {}, [socks("s", "me", "pivot"), forward("u", "pivot", "dns", "127.0.0.1:53/udp", 5353, protocol="udp")])


ONLY_TCP = network("me exit target", DEEP, INSIDE, [ligolo("l", "me", "exit")], [Entry("r", "me", "10.9.0.0/24", tunnel="l", network="deep", protocol="tcp")])
UDP_THEN_TCP = network(
    "me gateway next target", {"lan": "10.1.0.0/24", "mid": "10.2.0.0/24", **DEEP},
    {"me lan": "10.1.0.1", "gateway lan": "10.1.0.2", "gateway mid": "10.2.0.1", "next mid": "10.2.0.2", "next deep": "10.9.0.1", "target deep": "10.9.0.5"}, [],
    [Entry("u", "me", "10.9.0.0/24", gateway="10.1.0.2", protocol="udp"), Entry("t", "gateway", "10.9.0.0/24", gateway="10.2.0.2", protocol="tcp")],
)  # fmt: skip


def chained(leads_to: str, listens: Optional[str], protocol: str = "tcp") -> Records:
    return network(
        "me pivot exit target", {"mid": "10.8.0.0/24", **DEEP}, {"pivot mid": "10.8.0.2", **INSIDE},
        [forward("f", "me", "pivot", leads_to, 9999, protocol=protocol), socks("s", "pivot", "exit", listens)],
    )  # fmt: skip


def two_faced(listens: str) -> Records:
    return network(
        "me server exit target", {"lan": "10.1.0.0/24", "mgmt": "10.8.0.0/24", **DEEP},
        {"me lan": "10.1.0.1", "server lan": "10.1.0.2", "server mgmt": "10.8.0.2", **INSIDE}, [socks("s", "server", "exit", listens)],
    )  # fmt: skip


SCENARIOS = [
    # Right all along, so that a checker that always complains is noticed too.
    Scenario("a proxy reaches the network behind it", None, network("me exit target", DEEP, INSIDE, [socks("s", "me", "exit")]), "host:me", "host:target", "reachable", "reachable"),
    Scenario("a proxy carries no UDP", None, network("me exit target", DEEP, INSIDE, [socks("s", "me", "exit")]), "host:me", "host:target", "unreachable", "unreachable", 53, "udp"),
    Scenario("one port is not the host", None, network("me exit target", DEEP, INSIDE, [forward("f", "me", "exit", "10.9.0.5:443", 8443)]), "host:me", "host:target", "port_only", "port_only"),
    Scenario("the same range elsewhere is another network", None, network("me exit target other", {**DEEP, "twin": "10.9.0.0/24"}, {**INSIDE, "other twin": "10.9.0.5"}, [socks("s", "me", "exit")]), "host:me", "host:other", "unreachable", "unreachable"),
    # The findings of the review.
    Scenario("UDP forward behind SOCKS", 1, UDP_BEHIND_SOCKS, "host:me", "host:dns", "unreachable", "port_only"),
    Scenario("UDP forward behind SOCKS, by port", 1, UDP_BEHIND_SOCKS, "host:me", "host:dns", "unreachable", "reachable", 53, "udp"),
    Scenario("UDP forward into a proxy", 2, chained("127.0.0.1:1080/udp", "127.0.0.1", "udp"), "host:me", "host:target", "unreachable", "reachable"),
    Scenario("forward to loopback, proxy on another address", 2, chained("127.0.0.1:1080", "10.8.0.2"), "host:me", "host:target", "unreachable", "reachable"),
    Scenario("forward to where the proxy listens", None, chained("127.0.0.1:1080", "127.0.0.1"), "host:me", "host:target", "reachable", "reachable"),
    Scenario("proxy on an interface that is not reached", 3, two_faced("10.8.0.2"), "host:me", "host:target", "unreachable", "reachable"),
    Scenario("proxy on an address nobody recorded", 3, two_faced("10.77.0.1"), "host:me", "host:target", "uncertain", "reachable"),
    Scenario("proxy on the interface that is reached", None, two_faced("10.1.0.2"), "host:me", "host:target", "reachable", "reachable"),
    Scenario("a network with a part routed elsewhere", 4, NESTED, "host:me", "network:wide", "partial", "reachable"),
    Scenario("a host in the part routed elsewhere", None, NESTED, "host:me", "host:hidden", "unreachable", "unreachable"),
    Scenario(
        "the only route for UDP behind eight for TCP", 6,
        network("me pivot exit target", DEEP, {"pivot deep": "10.9.0.2", **INSIDE}, [*(socks(f"s{n}", "me", "pivot") for n in range(8)), ligolo("l", "me", "exit", state="reachable")],
                [Entry("r", "me", "10.9.0.0/24", tunnel="l", network="deep")]),
        "host:me", "host:target", "uncertain", "unreachable", 53, "udp",
    ),
    Scenario(
        "through a gateway, and back out on it", 7,
        network("me gateway server vault", {"lan": "10.1.0.0/24", "inner": "10.9.0.0/24", "secret": "10.77.0.0/24"},
                {"me lan": "10.1.0.1", "gateway lan": "10.1.0.2", "gateway inner": "10.9.0.1", "gateway secret": "10.77.0.1", "server inner": "10.9.0.8", "vault secret": "10.77.0.5"},
                [socks("back", "server", "gateway", "0.0.0.0")], [Entry("r", "me", "10.9.0.0/24", gateway="10.1.0.2", network="inner")]),
        "host:me", "host:vault", "reachable", "unreachable",
    ),
    Scenario(
        "a long certain route and a short doubtful one", 8,
        network("me g1 g2 g3 target", {"a": "10.1.0.0/24", "b": "10.2.0.0/24", "c": "10.3.0.0/24", "z": "10.4.0.0/24"},
                {"me a": "10.1.0.1", "g1 a": "10.1.0.2", "g1 b": "10.2.0.1", "g2 b": "10.2.0.2", "g2 c": "10.3.0.1", "g3 c": "10.3.0.2", "g3 z": "10.4.0.1", "target z": "10.4.0.5", "target a": "10.1.0.77?"}, [],
                [Entry("r1", "me", "10.4.0.0/24", gateway="10.1.0.2"), Entry("r2", "g1", "10.4.0.0/24", gateway="10.2.0.2"), Entry("r3", "g2", "10.4.0.0/24", gateway="10.3.0.2")]),
        "host:me", "host:target", "reachable", "uncertain",
    ),
    # Found by comparing with this simulator.
    Scenario("UDP by a route into a SOCKS tunnel", None, network("me exit target", DEEP, INSIDE, [socks("s", "me", "exit")], [Entry("r", "me", "10.9.0.0/24", tunnel="s", network="deep")]), "host:me", "host:target", "unreachable", "unreachable", 53, "udp"),
    Scenario(
        "an address taken by a narrower route", None,
        network("me exit other", {"wide": "10.1.0.0/16"}, {"exit wide": "10.1.0.1"}, [ligolo("w", "me", "exit"), ligolo("n", "me", "other")],
                [Entry("rw", "me", "10.1.0.0/25", tunnel="w", network="wide"), Entry("rn", "me", "10.1.0.0/26", tunnel="n")]),
        "host:me", "10.1.0.1", "unreachable", "partial",
    ),
    # Routes that only let one protocol through. The first version knew nothing of them.
    Scenario("UDP by a route that only takes TCP", None, ONLY_TCP, "host:me", "host:target", "unreachable", "reachable", 53, "udp"),
    Scenario("TCP by a route that only takes TCP", None, ONLY_TCP, "host:me", "host:target", "reachable", "reachable", 53, "tcp"),
    Scenario("TCP behind a gateway only UDP gets to", None, UDP_THEN_TCP, "host:me", "host:target", "unreachable", "reachable"),
    Scenario("an out-of-date address of a pivot", None, network("me exit", DEEP, {"exit deep": "10.9.0.1?"}, [ligolo("l", "me", "exit")], [Entry("r", "me", "10.9.0.0/24", tunnel="l", network="deep")]), "host:me", "host:exit", "uncertain", "reachable"),
]  # fmt: skip
