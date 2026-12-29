"""What is recorded about one operation, in the form routing needs.

Read from the database once and kept until any of those rows changes. Nothing is
decided here: records that look alike, such as two networks with one range, stay
apart.
"""
import bisect
import enum
import ipaddress
import re
import threading
import uuid
from collections import OrderedDict, defaultdict
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Optional

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.models.dependency import Dependency
from app.models.host import Host, NetworkInterface
from app.models.network import Network
from app.models.provenance import ReviewStatus
from app.models.routing import RoutingEntry
from app.models.tunnel import Tunnel, TunnelState, TunnelTechnology, TunnelType
from app.routing.policy import Trust


@dataclass(frozen=True, slots=True)
class Range:
    """Consecutive addresses: a network, a routing destination or one address."""

    version: int
    low: int
    high: int
    length: int

    def holds(self, other: "Range") -> bool:
        return self.version == other.version and self.low <= other.low and self.high >= other.high

    def holds_address(self, address: "Address") -> bool:
        return self.version == address.version and self.low <= address.value <= self.high

    @property
    def cidr(self) -> str:
        """Always with the length, as records have it."""
        return self.text if "/" in self.text else f"{self.text}/{self.length}"

    @property
    def text(self) -> str:
        """"10.5.0.0/25", or just the address when it is one."""
        low = ipaddress.IPv4Address(self.low) if self.version == 4 else ipaddress.IPv6Address(self.low)
        return str(low) if self.low == self.high else f"{low}/{self.length}"


@dataclass(frozen=True, slots=True)
class Address:
    version: int
    value: int
    text: str

    @property
    def range(self) -> Range:
        return Range(self.version, self.value, self.value, 32 if self.version == 4 else 128)


def range_of(cidr: str) -> Range:
    net = ipaddress.ip_network(cidr, strict=False)
    return Range(net.version, int(net.network_address), int(net.broadcast_address), net.prefixlen)


def address_of(value: str) -> Optional[Address]:
    try:
        parsed = ipaddress.ip_address(value.split("%")[0])
    except ValueError:
        return None
    return Address(parsed.version, int(parsed), str(parsed))


class Capability(enum.Enum):
    """What a tunnel can carry, going by what it is."""

    #: Any address routed into it.
    ROUTED = "routed"
    #: Any TCP connection its far end can open, for programs that speak SOCKS.
    PROXY = "proxy"
    #: One port, to one place.
    PORT = "port"
    #: Not recorded. Only its far end is known.
    UNSTATED = "unstated"


@dataclass(frozen=True, slots=True)
class Forward:
    """Where a single forwarded port comes out, as seen from the far end."""

    port: int
    protocol: str
    #: None when it is the far end itself.
    address: Optional[Address] = None
    #: Set when it was given as a name instead of an address.
    name: Optional[str] = None
    #: Which loopback address of the far end, if that was given.
    local: Optional[Address] = None


@dataclass(eq=False, slots=True)
class HostFact:
    id: str
    name: str
    hostname: Optional[str]


@dataclass(eq=False, slots=True)
class NetworkFact:
    id: str
    cidr: str
    label: Optional[str]
    range: Range

    @property
    def name(self) -> str:
        return f"{self.label} ({self.cidr})" if self.label else self.cidr


@dataclass(eq=False, slots=True)
class InterfaceFact:
    id: str
    host: str
    network: Optional[str]
    address: Address
    name: Optional[str]
    trust: Trust


@dataclass(eq=False, slots=True)
class TunnelFact:
    id: str
    source: str
    target: Optional[str]
    type: TunnelType
    technology: TunnelTechnology
    state: TunnelState
    state_updated_at: Optional[datetime]
    last_verified_at: Optional[datetime]
    listener_address: Optional[str]
    listener_port: Optional[int]
    protocol: Optional[str]
    forwards_to: Optional[str]
    trust: Trust
    capability: Capability
    forward: Optional[Forward] = None

    @property
    def transport(self) -> Optional[str]:
        """The only protocol it carries. None when it carries any, or nobody said."""
        if self.capability is Capability.PROXY:
            return "tcp"
        if self.capability is Capability.PORT:
            return self.forward.protocol if self.forward else transport_of(self.protocol)
        return None

    @property
    def listens(self) -> bool:
        """Whether connections are made to it, instead of packets being routed into it."""
        return self.capability in (Capability.PROXY, Capability.PORT)

    @property
    def kind(self) -> str:
        """"chisel socks :1080/tcp", as the interface names it."""
        listener = f" :{self.listener_port}" if self.listener_port else ""
        if listener and self.protocol:
            listener += f"/{self.protocol}"
        return f"{self.technology.value} {self.type.value.replace('_', ' ')}{listener}"


@dataclass(eq=False, slots=True)
class EntryFact:
    id: str
    host: str
    destination: str
    range: Range
    gateway: Optional[Address]
    interface: Optional[str]
    metric: Optional[int]
    network: Optional[str]
    tunnel: Optional[str]
    trust: Trust
    #: Set when nothing else gets through this way.
    protocol: Optional[str] = None

    @property
    def name(self) -> str:
        via = f" via {self.gateway.text}" if self.gateway else ""
        return self.destination + via + (f" ({self.interface})" if self.interface else "")


@dataclass(eq=False, slots=True)
class Area:
    """Addresses of one network that every recorded routing table treats alike.

    Usually the whole network. When some table sends part of it elsewhere, each
    such part is an area of its own, and so is every recorded address. The
    `whole` one then stands for what is left.
    """

    network: str
    range: Range
    #: The interfaces recorded in it.
    members: list[InterfaceFact]
    whole: bool


@dataclass(eq=False, slots=True)
class Row:
    """A line of a host's routing table: a network it is on, or a recorded entry."""

    range: Range
    network: Optional[str] = None
    interface: Optional[InterfaceFact] = None
    entry: Optional[EntryFact] = None


_FORWARD = re.compile(r"^(?:(?P<host>\[[^\]]+\]|[^:/\s]*):)?(?P<port>\d{1,5})(?:/(?P<protocol>tcp|udp))?$", re.I)


def parse_forward(value: Optional[str], protocol: Optional[str] = None) -> Optional[Forward]:
    """Read "10.5.0.20:443", "localhost:80/tcp" or "[fd00::1]:22"."""
    found = _FORWARD.match((value or "").strip())
    if found is None or not 0 < int(found["port"]) < 65536:
        return None
    kind = (found["protocol"] or protocol or "tcp").lower()
    host = (found["host"] or "").strip("[]")
    address = address_of(host)
    if address is None:
        local = host.lower() in ("", "localhost")
        return Forward(int(found["port"]), kind, name=None if local else host)
    parsed = ipaddress.ip_address(address.text)
    if parsed.is_loopback or parsed.is_unspecified:
        return Forward(int(found["port"]), kind, local=address if parsed.is_loopback else None)
    return Forward(int(found["port"]), kind, address=address)


def transport_of(protocol: Optional[str]) -> Optional[str]:
    """"tcp" or "udp" out of what a tool or a person wrote, such as "tcp4"."""
    return next((kind for kind in ("tcp", "udp") if (protocol or "").lower().startswith(kind)), None)


def _capability(type_: TunnelType, technology: TunnelTechnology, listens: bool) -> Capability:
    if type_ is TunnelType.SOCKS:
        return Capability.PROXY
    main = type_ is TunnelType.OTHER or (type_ is TunnelType.REVERSE_TUNNEL and not listens)
    if technology is TunnelTechnology.LIGOLO and main:
        # An agent's own tunnel, as opposed to a listener opened on the agent.
        return Capability.ROUTED
    return Capability.UNSTATED if type_ is TunnelType.OTHER else Capability.PORT


def carries_routes(tunnel: Tunnel) -> bool:
    """Whether packets can be routed into it at all."""
    listens = bool(tunnel.listener_port or tunnel.forwards_to)
    return _capability(tunnel.tunnel_type, tunnel.technology, listens) is not Capability.PORT


@dataclass
class Facts:
    hosts: dict[str, HostFact] = field(default_factory=dict)
    networks: dict[str, NetworkFact] = field(default_factory=dict)
    interfaces: list[InterfaceFact] = field(default_factory=list)
    tunnels: dict[str, TunnelFact] = field(default_factory=dict)
    entries: list[EntryFact] = field(default_factory=list)
    #: For each tunnel, those it needs to keep working.
    needs: dict[str, list[str]] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.interfaces_of: dict[str, list[InterfaceFact]] = defaultdict(list)
        self.members_of: dict[str, list[InterfaceFact]] = defaultdict(list)
        self.at_address: dict[tuple[int, int], list[InterfaceFact]] = defaultdict(list)
        for item in self.interfaces:
            self.interfaces_of[item.host].append(item)
            self.at_address[(item.address.version, item.address.value)].append(item)
            if item.network is not None:
                self.members_of[item.network].append(item)
        self.tunnels_from: dict[str, list[TunnelFact]] = defaultdict(list)
        self.tunnels_to: dict[str, list[TunnelFact]] = defaultdict(list)
        for tunnel in self.tunnels.values():
            self.tunnels_from[tunnel.source].append(tunnel)
            if tunnel.target is not None:
                self.tunnels_to[tunnel.target].append(tunnel)
        self.entries_of: dict[str, list[EntryFact]] = defaultdict(list)
        self.entries_into: dict[str, list[EntryFact]] = defaultdict(list)
        for entry in self.entries:
            self.entries_of[entry.host].append(entry)
            if entry.tunnel is not None:
                self.entries_into[entry.tunnel].append(entry)
        self.table = {host: self._table(host) for host in self.hosts}
        self._areas()

    def _table(self, host: str) -> list[Row]:
        rows: list[Row] = []
        attached: dict[str, Range] = {}
        for item in self.interfaces_of.get(host, ()):
            if item.network is not None and item.network not in attached:
                attached[item.network] = self.networks[item.network].range
                rows.append(Row(attached[item.network], network=item.network, interface=item))
        on_link = set(attached.values())
        for entry in self.entries_of.get(host, ()):
            # Every system also lists the networks it is on as routes.
            if entry.gateway is None and entry.tunnel is None and entry.range in on_link:
                continue
            rows.append(Row(entry.range, entry=entry))
        return rows

    def _areas(self) -> None:
        starts: dict[int, list[tuple[int, int]]] = {4: [], 6: []}
        for range_ in {row.range for rows in self.table.values() for row in rows}:
            starts[range_.version].append((range_.low, range_.length))
        for found in starts.values():
            found.sort()
        self.areas_of: dict[str, list[Area]] = {}
        #: Of networks some table splits, the parts it treats differently.
        self.parts_of: dict[str, list[Area]] = {}
        self._split: set[str] = set()
        for network in self.networks.values():
            own, members = network.range, self.members_of.get(network.id, [])
            inside = starts[own.version]
            at = bisect.bisect_left(inside, (own.low, 0))
            bits = 32 if own.version == 4 else 128
            parts = []
            while at < len(inside) and inside[at][0] <= own.high:
                low, length = inside[at]
                if length > own.length:
                    parts.append(Range(own.version, low, low + (1 << (bits - length)) - 1, length))
                at += 1
            split = bool(parts)
            if split:
                self._split.add(network.id)
            regular = [m for m in members if own.holds_address(m.address)]
            areas = [Area(network.id, own, [] if split else regular, whole=True)]
            alone = [m for m in members if split or not own.holds_address(m.address)]
            by_address: dict[int, list[InterfaceFact]] = defaultdict(list)
            for member in alone:
                by_address[member.address.value].append(member)
            areas += [Area(network.id, same[0].address.range, same, whole=False) for same in by_address.values()]
            if split:
                known = {area.range: area for area in areas}
                self.parts_of[network.id] = [known.get(p) or Area(network.id, p, [], whole=False) for p in parts]
                areas += [area for area in self.parts_of[network.id] if area.range not in known]
            self.areas_of[network.id] = areas
        #: By range, then by network: the same range can belong to many networks.
        self.areas_by_range: dict[Range, dict[str, Area]] = defaultdict(dict)
        for areas in self.areas_of.values():
            for area in areas:
                self.areas_by_range[area.range].setdefault(area.network, area)
        ranges = sorted(self.areas_by_range, key=lambda r: (r.version, r.low, r.length))
        self._ranges = {v: [r for r in ranges if r.version == v] for v in (4, 6)}
        self._lows = {v: [r.low for r in found] for v, found in self._ranges.items()}
        self._lengths = {v: sorted({r.length for r in found}) for v, found in self._ranges.items()}

    def ranges_touching(self, range_: Range) -> list[Range]:
        """Of the areas inside a range, and of those it covers a part of."""
        lows, bits = self._lows[range_.version], 32 if range_.version == 4 else 128
        start, end = bisect.bisect_left(lows, range_.low), bisect.bisect_right(lows, range_.high)
        found = [r for r in self._ranges[range_.version][start:end] if r.length >= range_.length]
        for length in self._lengths[range_.version]:
            if length >= range_.length:
                break
            size = 1 << (bits - length)
            low = range_.low // size * size
            wider = Range(range_.version, low, low + size - 1, length)
            if wider in self.areas_by_range:
                found.append(wider)
        return found

    def area_at(self, network: str, address: Address) -> Area:
        """The area an address of this network falls in. New when none is recorded for it."""
        whole, *single = self.areas_of[network]
        for area in single:
            if area.range == address.range:
                return area
        return Area(network, address.range, [], whole=False) if network in self._split else whole

    def down_below(self, tunnel: TunnelFact) -> Optional[TunnelFact]:
        """A disconnected tunnel this one is recorded as needing, directly or not."""
        seen, waiting = {tunnel.id}, list(self.needs.get(tunnel.id, ()))
        while waiting:
            id_ = waiting.pop()
            needed = self.tunnels.get(id_)
            if id_ in seen or needed is None:
                continue
            if needed.state is TunnelState.DISCONNECTED:
                return needed
            seen.add(id_)
            waiting += self.needs.get(id_, ())
        return None

    def networks_with(self, address: Address) -> list[NetworkFact]:
        return [n for n in self.networks.values() if n.range.holds_address(address)]


def _trust(row: Any) -> Trust:
    return Trust(
        source=row.evidence_source,
        recorded_at=row.created_at,
        observed_at=row.last_observed_at,
        stale_since=row.stale_since,
        confirmed=row.review_status is ReviewStatus.CONFIRMED,
    )


def _columns(model: Any, *names: str) -> list[Any]:
    shared = ("id", "evidence_source", "created_at", "last_observed_at", "stale_since", "review_status")
    return [getattr(model, name) for name in (*shared, *names)]


def _id(value: Optional[uuid.UUID]) -> Optional[str]:
    return None if value is None else str(value)


def load(session: Session, operation_id: uuid.UUID) -> Facts:
    """Rejected records are left out, with everything that belongs to them."""

    def rows(model: Any, *names: str) -> Any:
        stmt = select(*_columns(model, *names)).where(model.review_status != ReviewStatus.REJECTED)
        if hasattr(model, "operation_id"):
            stmt = stmt.where(model.operation_id == operation_id)
        else:
            stmt = stmt.join(Host, model.host_id == Host.id).where(Host.operation_id == operation_id)
        return session.execute(stmt.order_by(model.created_at, model.id))

    hosts = {
        str(r.id): HostFact(str(r.id), r.hostname or r.observed_name or f"unnamed {str(r.id)[:8]}", r.hostname)
        for r in rows(Host, "hostname", "observed_name")
    }
    networks = {
        str(r.id): NetworkFact(str(r.id), r.cidr, r.label, range_of(r.cidr)) for r in rows(Network, "cidr", "label")
    }
    interfaces = []
    for r in rows(NetworkInterface, "host_id", "network_id", "ip_address", "interface_name"):
        address = address_of(r.ip_address)
        if str(r.host_id) in hosts and address is not None:
            network = _id(r.network_id)
            interfaces.append(
                InterfaceFact(
                    str(r.id), str(r.host_id), network if network in networks else None, address,
                    r.interface_name, _trust(r),
                )
            )  # fmt: skip
    tunnels = {}
    for r in rows(
        Tunnel, "source_host_id", "target_host_id", "tunnel_type", "technology", "state", "state_updated_at",
        "last_verified_at", "listener_address", "listener_port", "listener_protocol", "forwards_to",
    ):  # fmt: skip
        target = _id(r.target_host_id)
        if str(r.source_host_id) not in hosts or (target is not None and target not in hosts):
            continue
        capability = _capability(r.tunnel_type, r.technology, bool(r.listener_port or r.forwards_to))
        tunnels[str(r.id)] = TunnelFact(
            str(r.id), str(r.source_host_id), target, r.tunnel_type, r.technology, r.state, r.state_updated_at,
            r.last_verified_at, r.listener_address, r.listener_port, r.listener_protocol, r.forwards_to, _trust(r),
            capability, parse_forward(r.forwards_to, r.listener_protocol) if capability is Capability.PORT else None,
        )  # fmt: skip
    entries = []
    for r in rows(RoutingEntry, "host_id", "destination", "gateway", "interface_name", "metric", "network_id", "tunnel_id", "protocol"):
        if str(r.host_id) not in hosts:
            continue
        network, tunnel = _id(r.network_id), _id(r.tunnel_id)
        entries.append(
            EntryFact(
                str(r.id), str(r.host_id), r.destination, range_of(r.destination),
                address_of(r.gateway) if r.gateway else None, r.interface_name, r.metric,
                network if network in networks else None, tunnel if tunnel in tunnels else None, _trust(r),
                r.protocol,
            )
        )  # fmt: skip
    needs: dict[str, list[str]] = defaultdict(list)
    for dependent, needed in session.execute(
        select(Dependency.dependent_tunnel_id, Dependency.depends_on_tunnel_id)
        .join(Tunnel, Tunnel.id == Dependency.dependent_tunnel_id)
        .where(Tunnel.operation_id == operation_id)
        .order_by(Dependency.created_at, Dependency.id)
    ):
        needs[str(dependent)].append(str(needed))
    return Facts(hosts, networks, interfaces, tunnels, entries, needs)


#: Every version of a row has its own place and transaction, so any change to
#: any row, including one that leaves updated_at alone, gives another answer.
_ROWS = "SELECT count(*) || ':' || coalesce(sum(hashtextextended(x.ctid::text || x.xmin::text, 0)), 0) FROM {} x"
_FINGERPRINT = text(
    "SELECT "
    + ", ".join(
        f"({_ROWS.format(table)} WHERE x.operation_id = :operation)" for table in ("hosts", "networks", "tunnels")
    )
    + ", "
    + ", ".join(
        f"({_ROWS.format(table)} JOIN hosts h ON h.id = x.host_id WHERE h.operation_id = :operation)"
        for table in ("network_interfaces", "routing_entries")
    )
    + f", ({_ROWS.format('dependencies')} JOIN tunnels t ON t.id = x.dependent_tunnel_id "
    "WHERE t.operation_id = :operation)"
)

#: Operations kept at once. One is a few megabytes at a thousand hosts.
_KEPT = 8
_cache: "OrderedDict[tuple[uuid.UUID, Any], Facts]" = OrderedDict()
_lock = threading.Lock()


def facts_for(session: Session, operation_id: uuid.UUID) -> Facts:
    """Asked before reading, so a change made in between is noticed next time."""
    key = (operation_id, tuple(session.execute(_FINGERPRINT, {"operation": operation_id}).one()))
    with _lock:
        if key in _cache:
            _cache.move_to_end(key)
            return _cache[key]
    facts = load(session, operation_id)
    with _lock:
        for old in [k for k in _cache if k[0] == operation_id]:
            del _cache[old]
        _cache[key] = facts
        while len(_cache) > _KEPT:
            _cache.popitem(last=False)
    return facts
