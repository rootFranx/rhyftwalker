"""Which moves the records allow, as a graph that starts at one place.

A node is a position, and positions differ in what can be done from them:

- At a host, connections can be opened: anything it is attached to, routes to or
  has a tunnel from is open. A SOCKS proxy or an agent gives this.
- Through a host, only packets already on their way to one area get further,
  by that host's own routing table. A route into a tunnel or a gateway gives this.
- An arrived host answers at its address. That alone does not let anyone use it.
- Facing a host at one of its addresses, whatever listens on that address is open.
- A single port is just that.

Every position also says which protocol can still be sent from there. A SOCKS
proxy leaves TCP, a forward leaves its own, and nothing later can widen it again.

Keeping these apart is what stops one forwarded port from looking like a way
into a network. Every routing table is consulted the way the machine itself
does it, most specific entry first, so a range that leads to one network is
never taken to lead to another that merely has the same addresses.

Moves that something stands in the way of are only added when asked for. They
are how a dead end is explained, and never part of a route.
"""
import ipaddress
from collections import deque
from collections.abc import Iterator
from dataclasses import dataclass, field, replace
from datetime import datetime
from typing import Any, Optional

from app.models.tunnel import TunnelState
from app.routing import actions as act
from app.routing.facts import Address, Area, Capability, EntryFact, Facts, Forward, InterfaceFact, NetworkFact, Range, Row, TunnelFact, address_of, transport_of
from app.routing.policy import Freshness, Standing, standing_of_record, standing_of_state
from app.schemas.action import Action

Node = tuple[Any, ...]
START: Node = ("start",)

# Only for putting routes in order: whole numbers, so that sums are exact.
# Every reason to doubt a step costs more than any certain route can add up to,
# so a certain route always comes first, however long. Covering only part of a
# network comes in between.
STEP = 5
_TUNNEL = 10
_AGEING = 1
_PROXIED = 2
_ASSUMED = 50
_PARTIAL = 100_000
DOUBTFUL = 1_000_000
_NOT_UP = {TunnelState.CONNECTED: 0, TunnelState.REACHABLE: 5 * DOUBTFUL, TunnelState.UNKNOWN: 10 * DOUBTFUL}
_STALE_TUNNEL = 8 * DOUBTFUL
_STALE_RECORD = DOUBTFUL
_INFERRED = 2 * DOUBTFUL
_BLOCKED = 10**12
#: Entries named in one sentence.
_NAMED = 3


@dataclass(frozen=True, slots=True)
class Block:
    """Why a move cannot be made."""

    code: str
    message: str
    #: What would settle or fix it, when there is something to do.
    remedy: Optional[str] = None
    refs: tuple[tuple[str, str], ...] = ()
    #: Ways to carry out the remedy.
    actions: tuple[Action, ...] = ()


@dataclass(eq=False, slots=True)
class Move:
    source: Node
    target: Node
    #: None for a change of position that takes no step, such as arriving where one is.
    kind: Optional[str]
    cost: int = 0
    host: Optional[str] = None
    to_host: Optional[str] = None
    network: Optional[str] = None
    tunnel: Optional[TunnelFact] = None
    entry: Optional[EntryFact] = None
    interfaces: tuple[Any, ...] = ()
    address: Optional[str] = None
    forward: Optional[Forward] = None
    #: Holds, but nobody recorded it: named with the step.
    assumptions: tuple[str, ...] = ()
    #: Set when only this part of the destination network is covered.
    part: Optional[str] = None
    inferred: bool = False
    #: Reasons to doubt that this holds at the moment.
    doubts: tuple[str, ...] = ()
    block: Optional[Block] = None


@dataclass
class Explored:
    moves: dict[Node, list[Move]] = field(default_factory=dict)
    #: The same place can be got to with different protocols left. By place, without them.
    places: dict[Node, list[Node]] = field(default_factory=dict)


@dataclass(slots=True)
class Choice:
    """What one routing table says about one range."""

    covering: list[Row]
    #: Those in effect. More than one when nothing puts them in order.
    chosen: list[Row]
    #: Those for a part of the range.
    narrower: list[Row]


# A position ends with the protocol still possible there, or None for any. These
# are the places; a node is one of them with that added.


def at(host: str) -> Node:
    return ("at", host)


def arrived(host: str) -> Node:
    return ("arrived", host)


def on_network(area: Area, tag: Optional[str] = None) -> Node:
    return ("on", area.network, area.range, tag)


def port_of(host: Optional[str], address: Optional[Address], forward: Optional[Forward]) -> Node:
    """One port. `address` is None when it is reached from the host itself."""
    port, protocol = (forward.port, forward.protocol) if forward else (None, None)
    return ("port", host, address, port, protocol)


def lands_on(node: Node, area: Area, address: Address) -> bool:
    """Whether what gets through a host in this position includes one address of its own.

    `area` is the one the address falls in: a route for another part of the
    network says nothing about it, even if its range is wider.
    """
    _, _, _, entry, tag, sent, _ = node
    return tag is None and sent is area and (entry is None or entry.range.holds_address(address))


class Explorer:
    def __init__(
        self,
        facts: Facts,
        now: datetime,
        *,
        extra: Optional[Area] = None,
        aim: Optional[list[Area]] = None,
        protocol: Optional[str] = None,
    ) -> None:
        """`extra` is an area nothing is recorded in, asked for by address.

        `aim` turns on blocked moves, and limits the search to what matters for
        those areas. `protocol` is what has to get through, if that is known.
        """
        self.facts, self.now, self.extra, self.aim, self.protocol = facts, now, extra, aim, protocol
        self._standing: dict[str, Standing] = {}
        self._choices: dict[tuple[str, Range], Choice] = {}

    # -- walking --------------------------------------------------------

    def explore(self, source: tuple[str, str]) -> Explored:
        found = Explored()
        queue: deque[Node] = deque([START])
        while queue:
            node = queue.popleft()
            if node in found.moves:
                continue
            moves = list(self._start(*source) if node == START else self._from(node))
            found.moves[node] = moves
            if node[0] in ("at", "arrived", "on"):
                found.places.setdefault(node[:-1], []).append(node)
            queue.extend(move.target for move in moves)
        return found

    def _start(self, kind: str, id_: str) -> Iterator[Move]:
        if kind == "host":
            yield Move(START, (*at(id_), self.protocol), None)
            return
        # A network has no routing table of its own, so what it reaches is what
        # the hosts recorded on it reach, and the route says which one.
        for area in self._areas_of(id_):
            yield Move(START, (*on_network(area), self.protocol), None)
        first: dict[str, Any] = {}
        for item in sorted(self.facts.members_of.get(id_, ()), key=self.age):
            first.setdefault(item.host, item)
        for host, item in first.items():
            yield Move(
                START, (*at(host), self.protocol), "member", STEP + self.age(item), to_host=host, network=id_, interfaces=(item,),
                address=item.address.text,
            )  # fmt: skip

    def _areas_of(self, network: str) -> list[Area]:
        areas = self.facts.areas_of[network]
        return [*areas, self.extra] if self.extra is not None and self.extra.network == network else areas

    def _from(self, node: Node) -> Iterator[Move]:
        kind, via = node[0], node[-1]
        if kind == "at":
            yield Move(node, (*arrived(node[1]), via), None)
            for area in self._in_reach_of(node[1]):
                yield from self._routed(node, node[1], area, None)
            for tunnel in self.facts.tunnels_from.get(node[1], ()):
                yield from self._into(node, tunnel)
        elif kind == "through":
            _, host, _, entry, tag, area, _ = node
            own = [m for m in area.members if m.host == host and lands_on(node, area, m.address)]
            if own:
                yield self.lands(node, (*arrived(host), via), min(own, key=self.age))
            for item in own if self._offers(host) else ():
                yield self.lands(node, ("facing", host, item.address, via), item)
            if tag is not None:
                # A forwarded connection, to an address of this very host.
                port = port_of(host, tag[1], self.facts.tunnels[tag[0]].forward)
                held = [m for m in area.members if m.host == host and m.address == tag[1]]
                if held:
                    yield self.lands(node, port, min(held, key=self.age))
            yield from self._routed(node, host, area, tag)
            if entry is not None:
                yield from self._beyond(node, host, entry, area, tag)
        elif kind == "facing":
            for tunnel in self._offers(node[1]):
                yield from self._listener(node, tunnel, node[2])
        elif kind == "on":
            yield from self._deliver(node)
        elif kind == "port" and node[1] is not None and node[3] is not None:
            # A forward that comes out exactly where another tunnel listens.
            for tunnel in self._offers(node[1]):
                if tunnel.listener_port == node[3]:
                    yield from self._listener(node, tunnel, node[2])

    def lands(self, node: Node, target: Node, item: InterfaceFact) -> Move:
        """At an address of the host itself. Only a step of its own if that address is in doubt."""
        if not self.age(item):
            return Move(node, target, None, network=item.network)
        return Move(
            node, target, "delivery", STEP + self.age(item), to_host=item.host, network=item.network, interfaces=(item,),
            address=item.address.text,
        )  # fmt: skip

    def _offers(self, host: str) -> list[TunnelFact]:
        """The proxies and forwards that listen on a host."""
        return [t for t in self.facts.tunnels_from.get(host, ()) if t.listens]

    def _in_reach_of(self, host: str) -> list[Area]:
        found: dict[int, Area] = {id(area): area for area in self.aim or ()}
        ranges = dict.fromkeys(r for row in self.facts.table[host] for r in self.facts.ranges_touching(row.range))
        for range_ in ranges:
            areas = self.facts.areas_by_range[range_]
            networks = self._leads_to(host, range_)
            for area in areas.values() if networks is None else (areas[n] for n in networks if n in areas):
                found[id(area)] = area
        if self.extra is not None and any(row.range.holds(self.extra.range) for row in self.facts.table[host]):
            found[id(self.extra)] = self.extra
        return list(found.values())

    def _leads_to(self, host: str, range_: Range, deeper: bool = True) -> Optional[dict[str, None]]:
        # Its own addresses are reached without looking at its table.
        """The networks this host can take a range to. None when that depends on others.

        Only saves work: where a hundred networks share a range, a host is on
        one or two of them, and the rest need no closer look.
        """
        choice = self.choose(host, range_)
        networks: dict[str, None] = {
            i.network: None for i in self.facts.interfaces_of.get(host, ()) if i.network and range_.holds_address(i.address)
        }
        for row in (*choice.chosen, *choice.narrower):
            if row.network is not None:
                networks[row.network] = None
                continue
            assert row.entry is not None
            if row.entry.network is not None:
                networks[row.entry.network] = None
            far = self.facts.tunnels[row.entry.tunnel].target if row.entry.tunnel else None
            if row.entry.gateway is not None and row.entry.tunnel is None:
                known = self.facts.at_address.get((row.entry.gateway.version, row.entry.gateway.value), ())
                if any(m.host != host for m in known):
                    return None
            if far is not None:
                beyond = self._leads_to(far, range_, deeper=False) if deeper else None
                if beyond is None:
                    return None
                networks |= beyond
        return networks

    # -- one routing table ----------------------------------------------

    def choose(self, host: str, range_: Range) -> Choice:
        known = self._choices.get((host, range_))
        if known is not None:
            return known
        table = self.facts.table[host]
        covering = [r for r in table if r.range.holds(range_)]
        chosen: list[Row] = []
        if covering:
            most = max(r.range.length for r in covering)
            best = [r for r in covering if r.range.length == most]
            # The system prefers the network it is on, then the lowest metric.
            chosen = [r for r in best if r.entry is None] or best
            metrics = [r.entry.metric for r in chosen if r.entry]
            if metrics and None not in metrics:
                lowest = min(m for m in metrics if m is not None)
                chosen = [r for r in chosen if r.entry and r.entry.metric == lowest]
        narrower = [r for r in table if r.range != range_ and range_.holds(r.range)]
        choice = self._choices[(host, range_)] = Choice(covering, chosen, narrower)
        return choice

    def _routed(self, node: Node, host: str, area: Area, tag: Optional[str]) -> Iterator[Move]:
        choice = self.choose(host, area.range)
        covering, chosen = choice.covering, choice.chosen
        for row in chosen:
            for move in self._follow(node, host, row, area, tag):
                yield self._one_of(move, host, chosen, self._range(area))
        if area.whole:
            for row in choice.narrower:
                # What is as good as this entry is a matter of its own range.
                equal = self.choose(host, row.range).chosen
                for move in self._follow(node, host, row, area, tag):
                    if row in equal:
                        move = self._one_of(move, host, equal, row.range.text)
                    yield replace(move, part=self._row_name(row), cost=move.cost + _PARTIAL)
        if not self._explains(area):
            return
        for row in covering:
            if row in chosen:
                continue
            block = Block(
                "route_shadowed",
                f"{self._host(host)} sends {self._range(area)} by {self._row_name(chosen[0])}, "
                f"which takes precedence over {self._row_name(row)}.",
                "Remove or narrow the entry that takes precedence.",
                self._row_refs(chosen[0]) + self._row_refs(row),
                (self._correct_row(chosen[0]),),
            )
            for move in self._follow(node, host, row, area, tag):
                yield self._blocked(move, block)
        yield from self._unrouted(node, host, area, tag, chosen)

    def _one_of(self, move: Move, host: str, equal: list[Row], range_: str) -> Move:
        """A move by one of several entries that are as good as each other is in doubt."""
        if len(equal) < 2:
            return move
        names = [self._row_name(row) for row in equal[:_NAMED]]
        rest = [f"{len(equal) - _NAMED} more"] if len(equal) > _NAMED else []
        *most, last = names + rest
        doubt = (
            f"{self._host(host)} has {len(equal)} equal ways to send {range_}: {', '.join(most)} and {last}. "
            "Which one it uses is not recorded."
        )
        return replace(move, doubts=(doubt, *move.doubts), cost=move.cost + _INFERRED)

    def _explains(self, area: Area) -> bool:
        return self.aim is not None and any(area is wanted for wanted in self.aim)

    def _follow(self, node: Node, host: str, row: Row, area: Area, tag: Optional[str]) -> Iterator[Move]:
        """Where one line of the table takes traffic for the area."""
        onto = (*on_network(area, tag), node[-1])
        if row.interface is not None:
            # Any address it has there will do, so one that is out of date does not matter.
            same = [i for i in self.facts.interfaces_of[host] if i.network == row.network]
            item = min(same, key=self.age)
            step = Move(
                node, onto, "attached", STEP + self.age(item), host=host, network=area.network, interfaces=(item,),
            )  # fmt: skip
            if row.network == area.network:
                yield step
            elif self._explains(area):
                yield self._blocked(step, self._elsewhere(host, self._row_name(row), row.network, area, row))
            return
        entry = row.entry
        assert entry is not None
        via = node[-1]
        if entry.protocol is None or via == entry.protocol:
            yield from self._by_entry(node, host, entry, area, tag)
        elif via is None:
            # From here on, only what this entry lets through is left.
            for move in self._by_entry((*node[:-1], entry.protocol), host, entry, area, tag):
                yield replace(move, source=node)
        elif self._explains(area):
            block = Block(
                "route_other_protocol",
                f"The route {entry.name} on {self._host(host)} only lets {entry.protocol.upper()} through.",
                f"Record a route that carries {via.upper()}, or correct this one.", (("route", entry.id),),
                (
                    act.edit_route(entry),
                    act.route(f"Record a route for {via.upper()}", host, entry.range.cidr, protocol=via),
                ),
            )  # fmt: skip
            for move in self._by_entry(node, host, entry, area, tag):
                yield self._blocked(move, block)

    def _by_entry(self, node: Node, host: str, entry: EntryFact, area: Area, tag: Optional[str]) -> Iterator[Move]:
        if entry.tunnel is not None:
            yield from self._into_tunnel(node, host, entry, area, tag)
        elif entry.gateway is not None:
            yield from self._by_gateway(node, host, entry, area, tag)
        else:
            yield from self._on_link(node, host, entry, area, tag)

    def _into_tunnel(self, node: Node, host: str, entry: EntryFact, area: Area, tag: Optional[str]) -> Iterator[Move]:
        tunnel = self.facts.tunnels[entry.tunnel or ""]
        refs = (("route", entry.id), ("tunnel", tunnel.id))
        wrong = None
        fixes = [act.edit_route(entry), act.edit_tunnel(tunnel)]
        if tunnel.source != host:
            wrong = f"starts at {self._host(tunnel.source)}, not at {self._host(host)}"
        elif tunnel.capability is Capability.PORT:
            wrong = "forwards a single port, so it cannot carry a route"
        elif tunnel.target is None:
            wrong = "has no recorded far end"
            fixes.reverse()
        if wrong is not None:
            if self._explains(area):
                yield Move(
                    node, (*on_network(area, tag), node[-1]), "tunnel", _BLOCKED, host=host, tunnel=tunnel, entry=entry,
                    block=Block(
                        "route_misconfigured",
                        f"The route {entry.name} on {self._host(host)} points into a tunnel that {wrong}.",
                        "Correct the route or the tunnel.", refs, tuple(fixes),
                    ),
                )  # fmt: skip
            return
        assert tunnel.target is not None
        # Routed into a SOCKS proxy it is still a SOCKS proxy.
        block, left = self._mismatch(node[-1], tunnel), node[-1] or tunnel.transport
        move = Move(
            node, ("through", tunnel.target, tunnel.id, entry, tag, area, left), "tunnel",
            self._tunnel_cost(tunnel) + self.age(entry), host=host, to_host=tunnel.target, tunnel=tunnel, entry=entry,
        )  # fmt: skip
        if block is None:
            yield from self._if_up(move)
        elif self.aim is not None:
            yield self._blocked(move, block)

    def _by_gateway(self, node: Node, host: str, entry: EntryFact, area: Area, tag: Optional[str]) -> Iterator[Move]:
        gateway = entry.gateway
        assert gateway is not None
        near = [
            (item, network)
            for item in self.facts.interfaces_of.get(host, ())
            if item.network and (network := self.facts.networks[item.network]).range.holds_address(gateway)
        ]
        if not near:
            if self._explains(area):
                yield Move(
                    node, (*on_network(area, tag), node[-1]), "gateway", _BLOCKED, host=host, entry=entry,
                    block=Block(
                        "gateway_not_on_link",
                        f"The route {entry.name} on {self._host(host)} cannot work as recorded: {gateway.text} "
                        f"is not on any network {self._host(host)} is attached to.",
                        "Correct the gateway, or record the interface that leads to it.", (("route", entry.id),),
                        (act.edit_route(entry), act.interface(self._host(host), host=host)),
                    ),
                )  # fmt: skip
            return
        longest = max(network.range.length for _, network in near)
        links: dict[str, tuple[InterfaceFact, NetworkFact]] = {}
        for item, network in sorted(near, key=lambda pair: self.age(pair[0])):
            if network.range.length == longest:
                links.setdefault(network.id, (item, network))
        for item, network in links.values():
            for move in self._over(node, host, entry, gateway, item, network, area, tag):
                if len(links) > 1:
                    doubt = (
                        f"{self._host(host)} is on {len(links)} networks that could have the gateway {gateway.text}. "
                        "Which one it uses is not recorded."
                    )
                    move = replace(move, doubts=(doubt, *move.doubts), cost=move.cost + _INFERRED)
                yield move

    def _over(
        self, node: Node, host: str, entry: EntryFact, gateway: Address, item: InterfaceFact, network: NetworkFact,
        area: Area, tag: Optional[str],
    ) -> Iterator[Move]:  # fmt: skip
        """To a gateway over one of the networks a host is on."""
        holders = {
            m.host: m
            # Recorded twice for one host, the current record is the one that stays.
            for m in sorted(self.facts.at_address.get((gateway.version, gateway.value), ()), key=self.age, reverse=True)
            if m.network == network.id and m.host != host
        }
        for holder, held in holders.items():
            move = Move(
                node, ("through", holder, None, entry, tag, area, node[-1]), "gateway",
                2 * STEP + _ASSUMED + self.age(entry) + self.age(item) + self.age(held), host=host, to_host=holder,
                network=network.id, entry=entry, interfaces=(item, held), address=gateway.text,
                assumptions=(
                    f"Assumes {self._host(holder)} forwards packets for others, and that answers find their way back.",
                ),
            )  # fmt: skip
            yield move
        if not holders:
            move = Move(
                node, (*on_network(area, tag), node[-1]), "gateway", 2 * STEP + _ASSUMED + self.age(entry) + self.age(item),
                host=host, network=network.id, entry=entry, interfaces=(item,), address=gateway.text,
                assumptions=(f"No recorded host has the gateway's address {gateway.text}, so its own path is not known.",),
            )  # fmt: skip
            yield from self._if_leads_to(move, entry, area)

    def _on_link(self, node: Node, host: str, entry: EntryFact, area: Area, tag: Optional[str]) -> Iterator[Move]:
        """An entry that names only an interface: a network on it, or a tunnel nobody serves."""
        named = [
            i for i in self.facts.interfaces_of.get(host, ())
            if entry.interface and i.name == entry.interface and entry.range.holds_address(i.address)
        ]  # fmt: skip
        item = min(named, key=self.age) if named else None
        move = Move(
            node, (*on_network(area, tag), node[-1]), "attached",
            STEP + self.age(entry) + (self.age(item) if item else 0), host=host, network=area.network, entry=entry,
            interfaces=(item,) if item else (),
        )  # fmt: skip
        if item is not None:
            yield from self._if_leads_to(move, entry, area)
        elif self._explains(area):
            through = f"the interface {entry.interface}" if entry.interface else "no interface"
            yield self._blocked(
                move,
                Block(
                    "route_into_nothing",
                    f"The route {entry.name} on {self._host(host)} leads into {through}, and no recorded "
                    "address or running tunnel is behind it.",
                    "If it belongs to a tunnel, record which one it is. If not, record the interface.", (("route", entry.id),),
                    (
                        *([act.edit_route(entry, "Choose its tunnel")] if self.facts.tunnels_from.get(host) else []),
                        act.tunnel(f"Record a tunnel from {self._host(host)}", source=host),
                        act.interface(self._host(host), host=host, name=entry.interface),
                    ),
                ),
            )  # fmt: skip

    def _if_leads_to(self, move: Move, entry: EntryFact, area: Area) -> Iterator[Move]:
        """An entry whose far side is not recorded only proves the network it was recorded for."""
        if entry.network == area.network:
            yield move
        elif not self._explains(area):
            return
        elif entry.network is None:
            yield self._blocked(
                move,
                Block(
                    "gateway_unknown",
                    f"{self._host(move.host)} would send this by {entry.name}, but nothing recorded shows where "
                    "that leads.",
                    "Record the gateway as a host with its interfaces, or the network the route leads to."
                    if move.address
                    else "Record the network the route leads to.",
                    (("route", entry.id),),
                    (
                        *([act.host_at(move.address, move.network)] if move.address else []),
                        act.edit_route(entry, "Say which network it leads to", network=area.network),
                    ),
                ),
            )
        else:
            yield self._blocked(move, self._elsewhere(move.host, entry.name, entry.network, area, Row(entry.range, entry=entry)))

    def _beyond(self, node: Node, far: str, entry: EntryFact, area: Area, tag: Optional[str]) -> Iterator[Move]:
        """The entry says the far side reaches the network, but the far side's own path is not recorded."""
        if entry.network != area.network or any(r.range.holds(area.range) for r in self.facts.table[far]):
            return
        yield Move(
            node, (*on_network(area, tag), node[-1]), "beyond", STEP + _INFERRED, host=far, network=area.network,
            entry=entry, inferred=True,
            assumptions=(
                f"How {self._host(far)} reaches {self.facts.networks[area.network].name} is not recorded. "
                f"Only the route on {self._host(entry.host)} says that it does.",
            ),
        )  # fmt: skip

    def _unrouted(self, node: Node, host: str, area: Area, tag: Optional[str], chosen: list[Row]) -> Iterator[Move]:
        """Tunnels that could carry this, if only the host sent it their way."""
        used = {r.entry.tunnel for r in chosen if r.entry}
        for tunnel in self.facts.tunnels_from.get(host, ()):
            if tunnel.id in used or tunnel.target is None or not self._routes_are_known(tunnel):
                continue
            if not any(r.range.holds(area.range) for r in self.facts.table[tunnel.target]):
                continue
            wanted = self.facts.networks[area.network].cidr
            sent = f" It sends that range by {self._row_name(chosen[0])} instead." if chosen else ""
            move = Move(
                node, ("through", tunnel.target, tunnel.id, None, tag, area, node[-1]), "tunnel", self._tunnel_cost(tunnel),
                host=host, to_host=tunnel.target, tunnel=tunnel,
            )  # fmt: skip
            yield self._blocked(
                move,
                Block(
                    "no_route_through_tunnel",
                    f"{self._host(tunnel.target)} is attached to {wanted}, but no route on {self._host(host)} "
                    f"sends {wanted} into the tunnel to it.{sent}",
                    f"Add a route for {wanted} into that tunnel on {self._host(host)}.",
                    (("tunnel", tunnel.id), ("host", tunnel.target)),
                    (act.route("Add the route", host, wanted, tunnel=tunnel.id, network=area.network),),
                ),
            )

    # -- tunnels used as they are ---------------------------------------

    def _routes_are_known(self, tunnel: TunnelFact) -> bool:
        """Ligolo-ng reports its routes with its tunnels, so there a missing one is missing."""
        if self.facts.entries_into.get(tunnel.id):
            return tunnel.capability in (Capability.ROUTED, Capability.UNSTATED)
        return tunnel.capability is Capability.ROUTED and tunnel.trust.observed_at is not None

    def _into(self, node: Node, tunnel: TunnelFact) -> Iterator[Move]:
        """Into a tunnel from where it starts, if it carries what has to get through."""
        block = self._mismatch(node[-1], tunnel)
        for move in self._entered(node, tunnel):
            if block is None:
                yield move
            elif self.aim is not None:
                yield self._blocked(move, block)

    def _mismatch(self, via: Optional[str], tunnel: TunnelFact) -> Optional[Block]:
        carried, listening = tunnel.transport, transport_of(tunnel.protocol)
        name = f"The {tunnel.kind} tunnel from {self._host(tunnel.source)} to {self._host(tunnel.target)}"
        refs = (("tunnel", tunnel.id),)
        if tunnel.forward is not None and listening not in (None, carried):
            return Block(
                "protocol_conflict",
                f"{name} is recorded as listening for {(listening or '').upper()} but leading to a "
                f"{(carried or '').upper()} port. It cannot be both.",
                "Correct its protocol, or where it leads to.", refs, (act.edit_tunnel(tunnel),),
            )  # fmt: skip
        if via is None or carried in (None, via):
            return None
        if tunnel.capability is Capability.PROXY:
            return Block(
                "tcp_only", f"{name} is a SOCKS proxy, which only carries TCP.", "Use a routed tunnel for UDP.", refs,
                (act.routed_tunnel(tunnel.source, tunnel.target),),
            )  # fmt: skip
        if via == self.protocol:
            return Block("other_protocol", f"{name} only carries {(carried or '').upper()}.", None, refs)
        return Block(
            "tcp_only" if via == "tcp" else "other_protocol",
            f"{name} only carries {(carried or '').upper()}, and what leads to it only carries {via.upper()}.",
            f"Get to {self._host(tunnel.source)} through a routed tunnel." if via == "tcp" else None, refs,
            (act.routed_tunnel(None, tunnel.source),) if via == "tcp" else (),
        )  # fmt: skip

    def _entered(self, node: Node, tunnel: TunnelFact) -> Iterator[Move]:
        far, capability, via = tunnel.target, tunnel.capability, node[-1]
        if capability is Capability.PORT:
            yield from self._forwarded(node, tunnel)
            if self.aim is not None and far is not None:
                lands = f" ({tunnel.forwards_to})" if tunnel.forwards_to else ""
                yield self._blocked(
                    self._tunnel_move(node, tunnel, (*at(far), via)),
                    Block(
                        "single_port_only",
                        f"The {tunnel.kind} tunnel from {self._host(tunnel.source)} to {self._host(far)} forwards one "
                        f"port{lands}. It carries nothing else.",
                        f"Use a SOCKS or routed tunnel through {self._host(far)} to go further.",
                        (("tunnel", tunnel.id),),
                        (
                            act.tunnel("Record a SOCKS tunnel", source=tunnel.source, target=far, type_="socks"),
                            act.routed_tunnel(tunnel.source, far),
                        ),
                    ),
                )
            return
        if far is None:
            return
        if capability is Capability.PROXY:
            # Shown as blocked when UDP has to get through; what follows is then judged as UDP.
            yield from self._if_up(self._tunnel_move(node, tunnel, (*at(far), via or "tcp"), _PROXIED))
        elif self._routes_are_known(tunnel):
            # What lies beyond is up to the routes into it.
            yield from self._far_end(
                node, tunnel, f"No route to an address of {self._host(far)} leads into this tunnel. Only "
                "the tunnel itself is known to get there.",
            )  # fmt: skip
        elif capability is Capability.ROUTED:
            move = self._tunnel_move(node, tunnel, (*at(far), via), _INFERRED)
            move.inferred = True
            move.assumptions = (
                f"No route into this tunnel is recorded. Assumes {self._host(tunnel.source)} has one for "
                "whatever is reached through it.",
            )
            yield from self._if_up(move)
        else:
            yield from self._far_end(node, tunnel, "What this tunnel can carry is not recorded.")
            if self.aim is not None:
                yield self._blocked(
                    self._tunnel_move(node, tunnel, (*at(far), via)),
                    Block(
                        "capability_unknown",
                        f"What the {tunnel.kind} tunnel to {self._host(far)} can carry is not recorded, so nothing "
                        "beyond its far end is claimed.",
                        "Record the routes that use it, or record it as SOCKS or a port forward.",
                        (("tunnel", tunnel.id),),
                        (
                            act.route("Record a route into it", tunnel.source, tunnel=tunnel.id),
                            act.edit_tunnel(tunnel, "Say what kind it is"),
                        ),
                    ),
                )

    def _tunnel_move(self, node: Node, tunnel: TunnelFact, target: Node, extra: int = 0) -> Move:
        return Move(
            node, target, "tunnel", self._tunnel_cost(tunnel) + extra, host=tunnel.source, to_host=tunnel.target,
            tunnel=tunnel,
        )  # fmt: skip

    def _far_end(self, node: Node, tunnel: TunnelFact, doubt: str) -> Iterator[Move]:
        """Its far end is all that is known. By which address is not."""
        far = tunnel.target or ""
        for target in (arrived(far), ("facing", far, None)) if self._offers(far) else (arrived(far),):
            move = self._tunnel_move(node, tunnel, (*target, node[-1]), _INFERRED)
            move.doubts = (doubt,)
            yield from self._if_up(move)

    def _forwarded(self, node: Node, tunnel: TunnelFact) -> Iterator[Move]:
        far, forward = tunnel.target, tunnel.forward
        if far is None:
            return
        move = self._tunnel_move(node, tunnel, port_of(far, forward.local if forward else None, forward))
        move.forward = forward
        if forward is None or (forward.address is None and forward.name is None):
            yield from self._if_up(move)
            return
        addresses = [forward.address] if forward.address else self._named(forward.name or "")
        own = {i.address for i in self.facts.interfaces_of.get(far, ())}
        for address in addresses:
            if address in own:
                there = replace(move, target=port_of(far, address, forward), address=address.text)
                if all(self.age(i) for i in self.facts.interfaces_of[far] if i.address == address):
                    there.doubts += (f"The address {address.text} on {self._host(far)} has not been seen for a while.",)
                    there.cost += _STALE_RECORD
                yield from self._if_up(there)
                continue
            tag = (tunnel.id, address)
            # From where it comes out, the address only means what that host makes of it.
            for network in self.facts.networks_with(address):
                area = self.facts.area_at(network.id, address)
                networks = self._leads_to(far, area.range)
                if networks is None or network.id in networks:
                    yield from self._if_up(replace(move, target=("through", far, tunnel.id, None, tag, area, forward.protocol)))

    def _named(self, name: str) -> list[Address]:
        hosts = [h for h in self.facts.hosts.values() if h.hostname and h.hostname.lower() == name.lower()]
        return [i.address for i in self.facts.interfaces_of.get(hosts[0].id, ())] if len(hosts) == 1 else []

    def _listener(self, node: Node, tunnel: TunnelFact, address: Optional[Address]) -> Iterator[Move]:
        """A proxy or forward that a connection to `address` on its machine may come to.

        For a port, no address means the machine's own loopback. Otherwise it
        means that nobody recorded which address one gets to.
        """
        inside = node[0] == "port" and (address is None or _loopback(address))
        block, doubt = self._accepts(tunnel, address, inside)
        for move in self._into(node, tunnel):
            if block is not None:
                if self.aim is not None and tunnel.target is not None and move.block is None:
                    yield self._blocked(move, block)
            elif doubt is not None:
                yield replace(move, doubts=(*move.doubts, doubt), cost=move.cost + _INFERRED)
            else:
                yield move

    def _accepts(
        self, tunnel: TunnelFact, address: Optional[Address], inside: bool
    ) -> tuple[Optional[Block], Optional[str]]:
        """Why a listener does not take a connection to an address, or why that is not certain."""
        where = (tunnel.listener_address or "").strip("[]").lower()
        name, listening = self._host(tunnel.source), address_of(where)
        refs = (("tunnel", tunnel.id),)
        if not where:
            if inside:
                return None, f"The address the {tunnel.kind} tunnel on {name} listens on is not recorded."
            return Block(
                "listener_unknown",
                f"Whether the {tunnel.kind} tunnel on {name} accepts connections from other machines is not recorded.",
                "Record the address it listens on.", refs, (act.edit_tunnel(tunnel, "Record the address"),),
            ), None  # fmt: skip
        local = where == "localhost" or (listening is not None and _loopback(listening))
        if local and not inside:
            return Block(
                "listener_local_only", f"The {tunnel.kind} tunnel on {name} only accepts connections from {name} itself.",
                None, refs,
            ), None  # fmt: skip
        elsewhere = Block(
            "listener_elsewhere",
            f"The {tunnel.kind} tunnel on {name} only listens on {where}, and this gets to "
            f"{address.text if address else 'its loopback address'}.",
            f"Find a way to {where} on {name}, or correct the address it listens on.", refs, (act.edit_tunnel(tunnel),),
        )  # fmt: skip
        if listening is None:
            return None, None if local else f"Which address of {name} the name {where} stands for is not recorded."
        if listening.value == 0:
            # Listening on every IPv6 address usually covers IPv4 as well. The reverse never holds.
            fits = address is None or listening.version == 6 or address.version == listening.version
            return (None, None) if fits else (elsewhere, None)
        if inside:
            return (None, None) if local and address in (None, listening) else (elsewhere, None)
        if address == listening:
            return None, None
        own = {i.address for i in self.facts.interfaces_of.get(tunnel.source, ()) if i.network is not None}
        if address is not None and listening in own:
            return elsewhere, None
        return None, f"Whether {where} on {name}, where this tunnel listens, can be connected to from there is not recorded."

    # -- arriving -------------------------------------------------------

    def _deliver(self, node: Node) -> Iterator[Move]:
        _, network, range_, tag, via = node
        area = next((a for a in self._areas_of(network) if a.range == range_), None)
        members = area.members if area is not None else []
        if tag is not None:
            tunnel = self.facts.tunnels[tag[0]]
            address: Address = tag[1]
            holders = [m for m in members if m.address == address]
            for item in holders:
                yield Move(
                    node, port_of(item.host, address, tunnel.forward), "delivery", STEP + self.age(item),
                    to_host=item.host, network=network, interfaces=(item,), address=address.text, forward=tunnel.forward,
                )  # fmt: skip
            if not holders:
                yield Move(
                    node, port_of(None, address, tunnel.forward), "delivery", STEP + _ASSUMED, network=network,
                    address=address.text, forward=tunnel.forward,
                )  # fmt: skip
            return
        by_host: dict[str, list[Any]] = {}
        for item in members:
            by_host.setdefault(item.host, []).append(item)
        for host, items in by_host.items():
            first = min(items, key=self.age)
            alike = [i for i in items if i is not first and self.age(i) == self.age(first)]
            yield self._delivered(node, (*arrived(host), via), [first, *alike])
            if self._offers(host):
                for item in items:
                    yield self._delivered(node, ("facing", host, item.address, via), [item])

    def _delivered(self, node: Node, target: Node, items: list[Any]) -> Move:
        return Move(
            node, target, "delivery", STEP + self.age(items[0]), to_host=items[0].host, network=node[1],
            interfaces=tuple(items), address=items[0].address.text,
        )  # fmt: skip

    # -- trust, and words -----------------------------------------------

    def standing(self, record: Any) -> Standing:
        """Of an interface or a routing entry."""
        known = self._standing.get(record.id)
        if known is None:
            known = self._standing[record.id] = standing_of_record(record.trust, self.now)
        return known

    def standing_of_tunnel(self, tunnel: TunnelFact) -> Standing:
        known = self._standing.get(tunnel.id)
        if known is None:
            known = self._standing[tunnel.id] = standing_of_state(
                tunnel.state, tunnel.state_updated_at, tunnel.last_verified_at, tunnel.trust.stale_since, self.now
            )
        return known

    def age(self, record: Any) -> int:
        return _STALE_RECORD if self.standing(record).stale else 0

    def _tunnel_cost(self, tunnel: TunnelFact) -> int:
        standing = self.standing_of_tunnel(tunnel)
        cost = _TUNNEL + _NOT_UP.get(tunnel.state, 0)
        if tunnel.state is not TunnelState.UNKNOWN and standing.stale:
            cost += _STALE_TUNNEL
        if self.facts.down_below(tunnel) is not None:
            cost += _STALE_TUNNEL
        return cost + (_AGEING if standing.freshness is Freshness.AGEING else 0)

    def _if_up(self, move: Move) -> Iterator[Move]:
        tunnel = move.tunnel
        if tunnel is None or tunnel.state is not TunnelState.DISCONNECTED:
            yield move
        elif self.aim is not None:
            yield self._blocked(
                move,
                Block(
                    "tunnel_disconnected",
                    f"The {tunnel.kind} tunnel from {self._host(tunnel.source)} to {self._host(tunnel.target)} is "
                    "disconnected.",
                    "Bring it back up, or report its state if it already is.", (("tunnel", tunnel.id),),
                    (act.report_state(tunnel),),
                ),
            )  # fmt: skip

    def _blocked(self, move: Move, block: Block) -> Move:
        """Keeps the first thing found in the way; the others show once that is dealt with."""
        return move if move.block else replace(move, block=block, cost=move.cost + _BLOCKED)

    def _host(self, id_: Optional[str]) -> str:
        return self.facts.hosts[id_].name if id_ in self.facts.hosts else "an unrecorded host"

    def _range(self, area: Area) -> str:
        if area.whole:
            return self.facts.networks[area.network].cidr
        return area.range.text

    def _row_name(self, row: Row) -> str:
        if row.entry is not None:
            return f"its route {row.entry.name}"
        return f"its own network {self.facts.networks[row.network or ''].name}"

    @staticmethod
    def _row_refs(row: Row) -> tuple[tuple[str, str], ...]:
        if row.entry is not None:
            return (("route", row.entry.id),)
        return (("network", row.network or ""),)

    @staticmethod
    def _correct_row(row: Row) -> Action:
        if row.entry is not None:
            return act.edit_route(row.entry, "Edit the entry in the way")
        assert row.interface is not None
        return act.edit_interface(row.interface)

    def _elsewhere(self, host: Optional[str], by: str, leads_to: Optional[str], area: Area, row: Row) -> Block:
        wanted, other = self.facts.networks[area.network], self.facts.networks[leads_to or ""]
        how = (
            f"{self._host(host)} is itself attached to {other.name} and sends {self._range(area)} there."
            if row.entry is None
            else f"{self._host(host)} sends {self._range(area)} by {by}, which leads to {other.name}."
        )
        remedy: Optional[str] = None
        actions: tuple[Action, ...] = ()
        if wanted.range == other.range:
            remedy, actions = "If the two records are one network, merge them.", (act.merge(wanted, other),)
        elif row.entry is not None:
            remedy = f"If this route does lead to {wanted.name}, correct it."
            actions = (act.edit_route(row.entry, network=wanted.id),)
        elif wanted.range.length > other.range.length:
            # A narrower route comes before the network it is part of.
            remedy = f"If another way leads there, record a route for {wanted.cidr} on {self._host(host)}."
            actions = (act.route("Record the route", host or "", wanted.cidr, network=wanted.id),)
        return Block(
            "leads_to_other_network",
            f"{how} That is recorded as a "
            f"different network from {wanted.name}, although the addresses overlap.",
            remedy,
            (("network", wanted.id), ("network", other.id), *self._row_refs(row)),
            actions,
        )


def _loopback(address: Address) -> bool:
    return ipaddress.ip_address(address.text).is_loopback
