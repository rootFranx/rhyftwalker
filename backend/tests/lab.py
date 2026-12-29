"""A network in memory, for route tests. Nothing here touches a database.

    lab = Lab()
    lab.net("lan", "10.0.0.0/24")
    lab.host("a", lan="10.0.0.1")
    lab.tunnel("t", "a", "b", "socks")

Every record is called by the name given to it, which is also its id.
"""
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from app.models.tunnel import TunnelState, TunnelTechnology, TunnelType
from app.routing.engine import Engine
from app.routing.facts import (
    Capability,
    EntryFact,
    Facts,
    HostFact,
    InterfaceFact,
    NetworkFact,
    TunnelFact,
    _capability,
    address_of,
    parse_forward,
    range_of,
)
from app.routing.policy import Trust
from app.schemas.route import ExplainedRoute, Interpretation

NOW = datetime(2026, 1, 10, 12, 0, tzinfo=timezone.utc)
LIGOLO, CHISEL, MANUAL = TunnelTechnology.LIGOLO, TunnelTechnology.CHISEL, TunnelTechnology.MANUAL


def ago(**kwargs: float) -> datetime:
    return NOW - timedelta(**kwargs)


def trust(seen: Optional[datetime]) -> Trust:
    """`seen` is when a tool last reported it. None for something typed in."""
    return Trust("tool" if seen else "manual", ago(days=2), seen, None, confirmed=seen is None)


class Lab:
    def __init__(self) -> None:
        self.hosts: dict[str, HostFact] = {}
        self.networks: dict[str, NetworkFact] = {}
        self.interfaces: list[InterfaceFact] = []
        self.tunnels: dict[str, TunnelFact] = {}
        self.entries: list[EntryFact] = []
        self.needs: dict[str, list[str]] = {}

    def net(self, name: str, cidr: str) -> None:
        self.networks[name] = NetworkFact(name, cidr, name, range_of(cidr))

    def host(self, name: str, /, *, seen: Optional[datetime] = None, **addresses: str) -> None:
        self.hosts[name] = HostFact(name, name, name)
        for network, address in addresses.items():
            self.iface(name, network, address, seen=seen)

    def iface(self, host: str, network: Optional[str], address: str, *, seen: Optional[datetime] = None) -> None:
        parsed = address_of(address)
        assert parsed
        id_ = f"{host}@{network}"
        if any(i.id == id_ for i in self.interfaces):
            id_ += f"/{address}"
        self.interfaces.append(InterfaceFact(id_, host, network, parsed, f"if-{network}", trust(seen)))

    def tunnel(
        self,
        name: str,
        source: str,
        target: Optional[str],
        kind: str = "socks",
        state: str = "connected",
        *,
        by: TunnelTechnology = MANUAL,
        to: Optional[str] = None,
        port: Optional[int] = None,
        protocol: Optional[str] = None,
        listens: Optional[str] = None,
        reported: Optional[datetime] = ago(minutes=1),
        verified: Optional[datetime] = None,
        seen: Optional[datetime] = None,
    ) -> None:
        type_ = TunnelType(kind)
        capability = _capability(type_, by, bool(port or to))
        if protocol is None and port:
            protocol = "udp" if (to or "").endswith("/udp") else "tcp"
        self.tunnels[name] = TunnelFact(
            name, source, target, type_, by, TunnelState(state), reported, verified, listens, port, protocol,
            to, trust(seen), capability, parse_forward(to, protocol) if capability is Capability.PORT else None,
        )  # fmt: skip

    def ligolo(self, name: str, source: str, target: str, *routes: tuple[str, Optional[str]], state: str = "connected") -> None:
        """An agent's tunnel as the adapter records it, with the routes into it."""
        self.tunnel(name, source, target, "other", state, by=LIGOLO, verified=ago(seconds=10), seen=ago(seconds=10))
        for cidr, network in routes:
            self.route(source, cidr, tunnel=name, network=network, dev=f"tun-{name}", seen=ago(seconds=10))

    def route(
        self,
        host: str,
        cidr: str,
        *,
        via: Optional[str] = None,
        tunnel: Optional[str] = None,
        network: Optional[str] = None,
        dev: Optional[str] = None,
        metric: Optional[int] = None,
        seen: Optional[datetime] = ago(minutes=5),
    ) -> None:
        self.entries.append(
            EntryFact(
                f"{host}>{cidr}>{via or tunnel or dev}", host, cidr, range_of(cidr), address_of(via) if via else None,
                dev, metric, network, tunnel, trust(seen),
            )
        )  # fmt: skip

    # -- asking -----------------------------------------------------------

    def engine(self) -> Engine:
        return Engine(Facts(self.hosts, self.networks, self.interfaces, self.tunnels, self.entries, self.needs), NOW)

    def all(self, source: str, destination: str, **options: Any) -> list[Interpretation]:
        return self.engine().trace(self._full(source), self._full(destination), **options).interpretations

    def ask(self, source: str, destination: str, **options: Any) -> Interpretation:
        [only] = self.all(source, destination, **options)
        return only

    def outcome(self, source: str, destination: str, **options: Any) -> str:
        return self.ask(source, destination, **options).outcome

    def reach(self, source: str) -> dict[str, str]:
        found = self.engine().reach(self._full(source))
        return {item.id: item.outcome for item in (*found.hosts, *found.networks)}

    def _full(self, name: str) -> str:
        if name in self.hosts:
            return f"host:{name}"
        return f"network:{name}" if name in self.networks else name


def hosts(route: ExplainedRoute) -> list[str]:
    return [route.steps[0].origin.name, *(step.to.name for step in route.steps if step.to.type == "host")]


def tunnels(route: ExplainedRoute) -> list[str]:
    return [step.tunnel_id for step in route.steps if step.tunnel_id]


def codes(found: Interpretation) -> list[str]:
    return [reason.code for reason in found.reasons]


def branch_office() -> Lab:
    """operator =socks=> pivot, which is also on the internal network with a database.

    What the first engine got wrong: it knew the tunnel and not the network.
    """
    lab = Lab()
    lab.net("internal", "10.5.0.0/24")
    lab.host("operator")
    lab.host("pivot", internal="10.5.0.1")
    lab.host("db", internal="10.5.0.20")
    lab.tunnel("t", "operator", "pivot", port=1080)
    return lab
