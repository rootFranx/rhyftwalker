"""Sends single connections through recorded networks, one address at a time.

This is a second opinion on `app.routing`, so it imports nothing from there and
works in another way. The engine searches a graph of positions for the best
route over whole ranges. This has no routes, costs, ranges or ranking: it takes
one connection to one address with one protocol, looks it up in one table after
another, and notes where it ends. Whatever a connection opens is used in turn,
until nothing new turns up.

A run follows either everything that may work, or, with `certain`, only what
nothing recorded puts in doubt. Two runs together tell certain, possible and no.
"""
import ipaddress
from collections.abc import Iterable
from dataclasses import dataclass
from typing import NamedTuple, Optional, Union

from routing_validation.records import Entry, Interface, Records, Tunnel

Address = Union[ipaddress.IPv4Address, ipaddress.IPv6Address]
BOTH = ("tcp", "udp")


class Port(NamedTuple):
    """One open port. `host` is None where no recorded host has the address."""

    host: Optional[str]
    network: Optional[str]
    address: Optional[Address]
    port: Optional[int]
    protocol: Optional[str]


class Opener(NamedTuple):
    """A host that new connections can be made from, with one protocol."""

    host: str
    protocol: str


@dataclass(frozen=True)
class Forward:
    """Where a forwarded port leads, as the far end of its tunnel understands it."""

    port: int
    protocol: str
    #: None together with `name` when it is the far end itself.
    address: Optional[Address] = None
    name: Optional[str] = None


def protocol_of(text: Optional[str]) -> Optional[str]:
    return next((p for p in BOTH if (text or "").lower().startswith(p)), None)


def address_of(text: Optional[str]) -> Optional[Address]:
    try:
        return ipaddress.ip_address((text or "").strip("[]"))
    except ValueError:
        return None


def forward_of(tunnel: Tunnel) -> Optional[Forward]:
    """Reads "10.5.0.20:443", "localhost:80/tcp", "[fd00::1]:22" or ":53/udp"."""
    place, slash, protocol = (tunnel.leads_to or "").strip().partition("/")
    host, _, port = place.rpartition(":")
    if not port.isdigit() or not 0 < int(port) < 65536 or (slash and protocol.lower() not in BOTH):
        return None
    kind = protocol.lower() or protocol_of(tunnel.protocol) or "tcp"
    if host.lower() in ("", "localhost"):
        return Forward(int(port), kind)
    address = address_of(host)
    if address is None:
        return Forward(int(port), kind, name=host)
    return Forward(int(port), kind, None if address.is_unspecified else address)


def role_of(tunnel: Tunnel) -> str:
    """What a tunnel does for whoever uses it.

    "proxy" opens connections at the far end, "routed" takes packets that a
    table sends into it, "forward" is one port, and "unstated" is anything else.
    """
    if tunnel.kind == "socks":
        return "proxy"
    listener = tunnel.port is not None or bool(tunnel.leads_to)
    if tunnel.technology == "ligolo" and (tunnel.kind == "other" or (tunnel.kind == "reverse_tunnel" and not listener)):
        return "routed"
    return "unstated" if tunnel.kind == "other" else "forward"


class Simulator:
    def __init__(
        self,
        records: Records,
        *,
        certain: bool,
        source: Optional[str] = None,
        source_network: Optional[str] = None,
        tunnels: Optional[set[str]] = None,
        hosts: Optional[set[str]] = None,
        explain: bool = False,
    ) -> None:
        """Starts from a host, or from every host on a network.

        `tunnels` and `hosts` limit what may be used. The tables stay as they
        are, so this tells what one route does by itself, or what a loss costs.
        """
        self.records, self.certain, self.tunnels, self.hosts = records, certain, tunnels, hosts
        self.explain = explain
        #: What happened, in order, when asked to `explain`.
        self.log: list[str] = []

        self.address = {i.id: ipaddress.ip_address(i.address) for i in records.interfaces}
        self.range = {id_: ipaddress.ip_network(cidr) for id_, cidr in records.networks.items()}
        self.destination = {e.id: ipaddress.ip_network(e.destination) for e in records.entries}
        self.by_id = {t.id: t for t in records.tunnels}
        self.interfaces_of: dict[str, list[Interface]] = {h: [] for h in records.hosts}
        for item in records.interfaces:
            self.interfaces_of[item.host].append(item)
        #: Every address at which an answer can change, for each network.
        self.probes = {id_: self._probes(id_) for id_ in records.networks}

        self.openers: set[Opener] = set()
        #: Hosts that answer at all, by protocol.
        self.arrived: set[tuple[str, str]] = set()
        #: Which address of them, on which network.
        self.answers: set[tuple[str, Optional[str], Address, str]] = set()
        #: Addresses that can be sent to on a network, taken or not.
        self.on: set[tuple[str, Address, str]] = set()
        self.ports: set[Port] = set()

        self._entered: set[tuple[str, str]] = set()
        self._sent: dict[tuple[str, Address, str, str], set[Optional[str]]] = {}
        self._run(source, source_network)

    # -- going on until nothing new turns up --------------------------------------

    def _run(self, source: Optional[str], source_network: Optional[str]) -> None:
        waiting: list[Opener] = []
        if source is not None:
            waiting = [Opener(source, protocol) for protocol in BOTH]
        elif source_network is not None:
            for protocol in BOTH:
                for address in self.probes[source_network]:
                    self.on.add((source_network, address, protocol))
                    waiting += self._land(None, address, source_network, protocol)
                waiting += [
                    Opener(i.host, protocol)
                    for i in self.records.interfaces
                    if i.network == source_network and self._current(i) and self._usable(i.host)
                ]
        while waiting:
            opener = waiting.pop()
            if opener in self.openers:
                continue
            self.openers.add(opener)
            self._note(f"{opener.host} can open {opener.protocol} connections")
            self.arrived.add(opener)
            self.answers |= {(opener.host, i.network, self.address[i.id], opener.protocol) for i in self.interfaces_of[opener.host]}
            for network, addresses in self.probes.items():
                for address in addresses:
                    for landed in self._send(opener.host, address, network, opener.protocol):
                        if landed is None:
                            self.on.add((network, address, opener.protocol))
                        waiting += self._land(landed, address, network, opener.protocol)
            for tunnel in self.records.tunnels:
                if tunnel.source == opener.host:
                    waiting += self._enter(tunnel, opener.protocol)

    def _probes(self, network: str) -> list[Address]:
        """The edges of every recorded range inside a network, and every recorded address.

        Between two edges all tables treat all addresses alike, so asking for
        these is asking for the whole network.
        """
        own = self.range[network]
        make = type(own.network_address)
        edges = {int(own[0]), int(own[-1])}
        for other in (*self.range.values(), *self.destination.values()):
            if other.version == own.version and int(other[0]) <= int(own[-1]) and int(own[0]) <= int(other[-1]):
                edges |= {int(other[0]) - 1, int(other[0]), int(other[-1]), int(other[-1]) + 1}
        edges |= {int(a) for a in self.address.values() if a.version == own.version}
        for tunnel in self.records.tunnels:
            forward = forward_of(tunnel)
            if forward and forward.address and forward.address.version == own.version:
                edges.add(int(forward.address))
        # A host can be recorded on a network with an address from outside its range.
        members = [self.address[i.id] for i in self.records.interfaces if i.network == network]
        inside: list[Address] = [make(edge) for edge in sorted(edges) if int(own[0]) <= edge <= int(own[-1])]
        return list(dict.fromkeys([*inside, *members]))

    # -- what can be used -----------------------------------------------------------

    def _usable(self, host: str) -> bool:
        return self.hosts is None or host in self.hosts

    def _current(self, record: Union[Interface, Entry]) -> bool:
        return not (self.certain and record.old)

    def _up(self, tunnel: Tunnel) -> bool:
        if tunnel.state == "disconnected" or (self.tunnels is not None and tunnel.id not in self.tunnels):
            return False
        return not self.certain or (tunnel.state == "connected" and not tunnel.old and not self._carrier_down(tunnel))

    def _carrier_down(self, tunnel: Tunnel) -> bool:
        """Whether something it needs, directly or not, is disconnected."""
        seen, waiting = {tunnel.id}, list(tunnel.needs)
        while waiting:
            needed = self.by_id.get(waiting.pop())
            if needed is None or needed.id in seen:
                continue
            if needed.state == "disconnected":
                return True
            seen.add(needed.id)
            waiting += needed.needs
        return False

    # -- one connection to one address -----------------------------------------------

    def _send(self, host: str, address: Address, network: str, protocol: str) -> set[Optional[str]]:
        """Where a connection ends that is meant for `address` on `network`.

        None is the network itself. A host means that packets came to it while
        passing through, and that the address is its own.
        """
        key = (host, address, network, protocol)
        if key in self._sent:
            return self._sent[key]
        ends: set[Optional[str]] = set()
        waiting: list[tuple[str, Optional[Entry]]] = [(host, None)]
        seen: set[tuple[str, Optional[str]]] = set()
        while waiting:
            here, sent_by = waiting.pop()
            mark = (here, sent_by.id if sent_by else None)
            if mark in seen or not self._usable(here):
                continue
            seen.add(mark)
            if sent_by is not None and self._has(here, address, network):
                ends.add(here)
            lines = self._look_up(here, address)
            if not lines and sent_by is not None and sent_by.network == network and not self.certain:
                # Only the table before this one says that it gets there from here.
                ends.add(None)
            if self.certain and len(lines) > 1:
                continue
            for line in lines:
                if isinstance(line, str):
                    if line == network and any(i.network == line and self._current(i) for i in self.interfaces_of[here]):
                        ends.add(None)
                elif self._current(line):
                    arrives, onward = self._follow(here, line, network, protocol)
                    if arrives:
                        ends.add(None)
                    waiting += [(next_, line) for next_ in onward]
        self._sent[key] = ends
        return ends

    def _look_up(self, host: str, address: Address) -> list[Union[str, Entry]]:
        """The lines of a table in use for an address: networks it is on, by id, or entries."""
        attached = dict.fromkeys(i.network for i in self.interfaces_of[host] if i.network)
        found: list[tuple[int, Union[str, Entry]]] = [
            (self.range[n].prefixlen, n) for n in attached if address in self.range[n]
        ]
        for entry in self.records.entries:
            if entry.host != host or address not in self.destination[entry.id]:
                continue
            if not entry.gateway and not entry.tunnel and any(self.range[n] == self.destination[entry.id] for n in attached):
                continue  # Its own network again, as every system lists it.
            found.append((self.destination[entry.id].prefixlen, entry))
        longest = max((length for length, _ in found), default=0)
        lines = [line for length, line in found if length == longest]
        networks: list[Union[str, Entry]] = [line for line in lines if isinstance(line, str)]
        if networks:
            return networks
        metrics = [line.metric for line in lines if isinstance(line, Entry) and line.metric is not None]
        if len(metrics) == len(lines) and metrics:
            return [line for line in lines if isinstance(line, Entry) and line.metric == min(metrics)]
        return lines

    def _follow(self, host: str, entry: Entry, network: str, protocol: str) -> tuple[bool, list[str]]:
        """Whether an entry puts packets on the network, and the hosts it hands them to."""
        if entry.protocol not in (None, protocol):
            return False, []
        if entry.tunnel is not None:
            tunnel = self.by_id[entry.tunnel]
            role = role_of(tunnel)
            fits = tunnel.source == host and role != "forward" and (role != "proxy" or protocol == "tcp")
            return False, [tunnel.target] if fits and tunnel.target is not None and self._up(tunnel) else []
        if entry.gateway is not None:
            return self._to_gateway(host, entry, ipaddress.ip_address(entry.gateway), network)
        there = [
            i for i in self.interfaces_of[host]
            if entry.interface and i.name == entry.interface and self.address[i.id] in self.destination[entry.id]
        ]  # fmt: skip
        return entry.network == network and any(self._current(i) for i in there), []

    def _to_gateway(self, host: str, entry: Entry, gateway: Address, network: str) -> tuple[bool, list[str]]:
        near = [(self.range[i.network].prefixlen, i) for i in self.interfaces_of[host] if i.network and gateway in self.range[i.network]]
        longest = max((length for length, _ in near), default=0)
        links = dict.fromkeys(i.network for length, i in near if length == longest)
        if self.certain and len(links) > 1:
            return False, []
        arrives, onward = False, []
        for link in links:
            if not any(i.network == link and self._current(i) for _, i in near):
                continue
            holders = [i for i in self.records.interfaces if i.network == link and self.address[i.id] == gateway and i.host != host]
            onward += [i.host for i in holders if self._current(i)]
            # Nobody recorded has the gateway's address, so only the entry says where it leads.
            arrives = arrives or (not holders and entry.network == network)
        return arrives, onward

    def _has(self, host: str, address: Address, network: Optional[str]) -> bool:
        return any(i.network == network and self.address[i.id] == address and self._current(i) for i in self.interfaces_of[host])

    # -- what answers there, and what that opens ------------------------------------

    def _holders(self, landed: Optional[str], address: Address, network: str) -> list[str]:
        if landed is not None:
            return [landed]
        hosts = dict.fromkeys(i.host for i in self.records.interfaces if i.network == network)
        return [h for h in hosts if self._usable(h) and self._has(h, address, network)]

    def _land(self, landed: Optional[str], address: Address, network: str, protocol: str) -> list[Opener]:
        opened: list[Opener] = []
        for host in self._holders(landed, address, network):
            if (host, network, address, protocol) not in self.answers:
                self._note(f"{host} answers {protocol} at {address} on {network}")
            self.arrived.add((host, protocol))
            self.answers.add((host, network, address, protocol))
            for tunnel in self._listeners(host):
                if self._accepts(tunnel, address, local=False):
                    opened += self._enter(tunnel, protocol)
        return opened

    def _listeners(self, host: str) -> list[Tunnel]:
        return [t for t in self.records.tunnels if t.source == host and role_of(t) in ("proxy", "forward")]

    def _accepts(self, tunnel: Tunnel, address: Optional[Address], *, local: bool) -> bool:
        """Whether a listener takes a connection made to `address` of its machine.

        `local` connections are made on the machine, to its loopback. Then no
        address stands for the usual one; otherwise, for one nobody recorded.
        """
        where = (tunnel.listens or "").strip("[]").lower()
        if not where:
            return local and not self.certain
        if where == "localhost":
            return local
        listening = address_of(where)
        if listening is None:
            return not self.certain
        if listening.is_loopback:
            return local and address in (None, listening)
        if listening.is_unspecified:
            return address is None or listening.version == 6 or address.version == 4
        if local:
            return False
        if address == listening:
            return True
        known = any(i.network and self.address[i.id] == listening for i in self.interfaces_of[tunnel.source])
        return not self.certain and (address is None or not known)

    def _enter(self, tunnel: Tunnel, protocol: str) -> list[Opener]:
        """A connection is made into a tunnel where it starts."""
        if (tunnel.id, protocol) in self._entered or tunnel.target is None:
            return []
        if not self._up(tunnel) or not self._usable(tunnel.source) or not self._usable(tunnel.target):
            return []
        self._entered.add((tunnel.id, protocol))
        role, far = role_of(tunnel), tunnel.target
        self._note(f"{protocol} enters {tunnel.id}, a {role} from {tunnel.source} to {far}")
        if role == "proxy":
            return [Opener(far, "tcp")] if protocol == "tcp" else []
        if role == "forward":
            return self._forward(tunnel, far, protocol)
        # Without a table that sends packets into it, using it rests on an assumption.
        if self.certain:
            return []
        tables_known = tunnel.by_tool or any(e.tunnel == tunnel.id for e in self.records.entries)
        if role == "routed" and not tables_known:
            return [Opener(far, protocol)]
        self.arrived.add((far, protocol))
        return [o for t in self._listeners(far) if self._accepts(t, None, local=False) for o in self._enter(t, protocol)]

    def _forward(self, tunnel: Tunnel, far: str, protocol: str) -> list[Opener]:
        listening, forward = protocol_of(tunnel.protocol), forward_of(tunnel)
        if listening not in (None, protocol):
            return []
        if forward is None:
            self.ports.add(Port(far, None, None, None, None))
            return []
        if forward.protocol != protocol:
            return []
        if forward.name is None and (forward.address is None or forward.address.is_loopback):
            self.ports.add(Port(far, None, forward.address, forward.port, protocol))
            return self._chain(far, forward.address, forward.port, protocol, local=True)
        opened: list[Opener] = []
        for address in [forward.address] if forward.address else self._named(forward.name or ""):
            own = [i for i in self.interfaces_of[far] if self.address[i.id] == address]
            if own:
                if any(self._current(i) for i in own):
                    self.ports |= {Port(far, i.network, address, forward.port, protocol) for i in own}
                    opened += self._chain(far, address, forward.port, protocol, local=False)
                continue
            for network in self.records.networks:
                for landed in self._send(far, address, network, protocol):
                    if landed is None:
                        self.ports.add(Port(None, network, address, forward.port, protocol))
                    for host in self._holders(landed, address, network):
                        self.ports.add(Port(host, network, address, forward.port, protocol))
                        opened += self._chain(host, address, forward.port, protocol, local=False)
        return opened

    def _named(self, name: str) -> list[Address]:
        """The addresses of a host, if only one goes by that name."""
        hosts = [h for h, hostname in self.records.hosts.items() if (hostname or "").lower() == name.lower()]
        return list(dict.fromkeys(self.address[i.id] for i in self.interfaces_of[hosts[0]])) if len(hosts) == 1 else []

    def _chain(self, host: str, address: Optional[Address], port: int, protocol: str, *, local: bool) -> list[Opener]:
        """A forward comes out on a host, where another tunnel may listen on that very port."""
        self._note(f"{protocol} comes out at port {port} of {host}")
        return [
            opener
            for tunnel in self._listeners(host)
            if tunnel.port == port and self._accepts(tunnel, address, local=local)
            for opener in self._enter(tunnel, protocol)
        ]

    def _note(self, what: str) -> None:
        if self.explain:
            self.log.append(what)


def ports_of(ports: Iterable[Port], host: str) -> set[str]:
    """The open ports of a host, named as the application names them."""
    return {f"{p.protocol}/{p.port}" if p.port else "a port nobody recorded" for p in ports if p.host == host}
