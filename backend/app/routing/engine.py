"""The questions the API asks. Each is answered from the facts alone."""
import re
import uuid
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Literal, Optional

from sqlalchemy.orm import Session

from app.routing import actions as act
from app.routing.explain import Explainer, port_name, reason_of
from app.routing.explore import DOUBTFUL, STEP, START, Explored, Explorer, Move, Node, arrived, at, lands_on, on_network
from app.routing.facts import Address, Area, Facts, Forward, InterfaceFact, address_of, facts_for, range_of
from app.routing.policy import BASIS_ORDER, FRESHNESS_ORDER, Standing
from app.routing.regions import Regions
from app.routing.search import best_routes, path_to, reached_without, signature, tree
from app.schemas.route import (
    ExplainedRoute,
    Interpretation,
    Outcome,
    ReachItem,
    RouteAlternative,
    RouteHop,
    RoutePlace,
    RouteReach,
    RouteReason,
    RouteRef,
    RouteTrace,
    SinglePointsOfFailureResponse,
    SpofHostResult,
    SpofTunnelResult,
)

#: Routes shown that would exist if something were put right.
_UNAVAILABLE = 3
#: The old answers give the cost of a tunnel that is up as 1.
_COST_UNIT = 10
_HOSTNAME = re.compile(r"^[\w.-]{1,255}$")


class UnknownPlaceError(Exception):
    """The place asked about is not part of this operation. The message says which."""


@dataclass
class Meaning:
    """One thing a destination can stand for."""

    label: str
    host: Optional[str] = None
    network: Optional[str] = None
    address: Optional[Address] = None
    holder: Optional[InterfaceFact] = None


@dataclass
class Found:
    """The best way to one position, in short."""

    certain: bool
    trust: Optional[Standing]
    tunnels: tuple[str, ...]


class Engine:
    def __init__(self, facts: Facts, now: Optional[datetime] = None) -> None:
        self.facts, self.now = facts, now or datetime.now(timezone.utc)

    @classmethod
    def of(cls, session: Session, operation_id: uuid.UUID) -> "Engine":
        return cls(facts_for(session, operation_id))

    # -- places -----------------------------------------------------------

    def _place(self, kind: str, id_: str) -> RoutePlace:
        if kind == "host" and id_ in self.facts.hosts:
            return RoutePlace(type="host", id=id_, name=self.facts.hosts[id_].name)
        if kind == "network" and id_ in self.facts.networks:
            return RoutePlace(type="network", id=id_, name=self.facts.networks[id_].name)
        raise UnknownPlaceError(f"No such {kind} in this operation")

    @staticmethod
    def _split(place: str) -> tuple[str, str]:
        kind, _, id_ = place.partition(":")
        return (kind, id_.strip()) if kind in ("host", "network") else ("", place.strip())

    def _source(self, place: str) -> tuple[tuple[str, str], RoutePlace]:
        kind, id_ = self._split(place)
        if not kind:
            raise UnknownPlaceError("Start from host:<id> or network:<id>")
        return (kind, id_), self._place(kind, id_)

    def meanings(self, destination: str) -> tuple[list[Meaning], Optional[str]]:
        """Everything the destination could be. Never picks one of several."""
        kind, value = self._split(destination)
        if kind:
            place = self._place(kind, value)
            if kind == "host":
                return [Meaning(place.name, host=value)], None
            return [Meaning(place.name, network=value)], None
        address = address_of(value)
        if address is not None:
            return self._holding(address)
        if "/" in value:
            try:
                wanted = range_of(value)
            except ValueError:
                return [], f"{value} is not a valid range."
            found = [Meaning(n.name, network=n.id) for n in self.facts.networks.values() if n.range == wanted]
            return found, None if found else f"No recorded network has the range {value}."
        if not _HOSTNAME.match(value):
            return [], "Enter a hostname, an address or a range."
        named = [h for h in self.facts.hosts.values() if h.name.lower() == value.lower()]
        return [Meaning(h.name, host=h.id) for h in named], None if named else f"No recorded host is called {value}."

    def _holding(self, address: Address) -> tuple[list[Meaning], Optional[str]]:
        # Recorded twice for one host on one network, it is still one address.
        held = list({(i.host, i.network): i for i in reversed(self.facts.at_address.get((address.version, address.value), []))}.values())[::-1]
        found = []
        for item in held:
            where = self.facts.networks[item.network].name if item.network else "no recorded network"
            label = f"{address.text}, {self.facts.hosts[item.host].name} on {where}"
            found.append(Meaning(label, host=item.host, network=item.network, address=address, holder=item))
        taken = {item.network for item in held}
        for network in self.facts.networks_with(address):
            if network.id not in taken:
                label = f"{address.text} on {network.name}, no host recorded there"
                found.append(Meaning(label, network=network.id, address=address))
        return found, None if found else f"No recorded network contains {address.text}, and no recorded host has it."

    # -- one destination -----------------------------------------------------

    def trace(
        self,
        source: str,
        destination: str,
        *,
        port: Optional[int] = None,
        protocol: Literal["tcp", "udp"] = "tcp",
        count: int = 5,
    ) -> RouteTrace:
        start, place = self._source(source)
        meanings, detail = self.meanings(destination)
        asked = (port, protocol) if port is not None else None
        plain: Optional[tuple[Explorer, Explored]] = None
        found = []
        for meaning in meanings:
            areas, extra = self._areas(meaning)
            if plain is None or extra is not None:
                explorer = Explorer(self.facts, self.now, extra=extra, protocol=protocol if asked else None)
                ready = (explorer, explorer.explore(start))
                if extra is None:
                    plain = ready
            else:
                ready = plain
            found.append(self._interpret(start, place, meaning, areas, extra, ready, asked, count))
        return RouteTrace(
            source=place, destination=destination, port=port, protocol=protocol, ambiguous=len(found) > 1,
            detail=detail, interpretations=found,
        )  # fmt: skip

    def _areas(self, meaning: Meaning) -> tuple[list[Area], Optional[Area]]:
        if meaning.address is not None:
            if meaning.network is None:
                return [], None
            area = self.facts.area_at(meaning.network, meaning.address)
            return [area], None if any(area is a for a in self.facts.areas_of[meaning.network]) else area
        if meaning.network is not None:
            return [self.facts.areas_of[meaning.network][0]], None
        areas: dict[int, Area] = {}
        for item in self.facts.interfaces_of.get(meaning.host or "", ()):
            if item.network is not None:
                area = self.facts.area_at(item.network, item.address)
                areas[id(area)] = area
        return list(areas.values()), None

    def _goals(self, explorer: Explorer, explored: Explored, meaning: Meaning, areas: list[Area]) -> tuple[Explored, list[Node]]:
        """Where a route has to end. For an address that includes the last step, to it."""
        places = explored.places
        if meaning.address is None:
            return explored, places.get(arrived(meaning.host) if meaning.host else on_network(areas[0]), [])
        goal: Node = ("address", meaning.host, meaning.address)
        extra: dict[Node, list[Move]] = {}
        if meaning.host is not None:
            own = list(places.get(at(meaning.host), ()))
            extra = {node: [Move(node, goal, None)] for node in own}
            if meaning.holder is not None and areas:
                holder = self._freshest(explorer, meaning.holder)
                for node in explored.moves:
                    if node[:2] == ("through", meaning.host) and lands_on(node, areas[0], meaning.address):
                        extra[node] = [explorer.lands(node, goal, holder)]
        if meaning.network is not None:
            item = self._freshest(explorer, meaning.holder) if meaning.holder else None
            for here in places.get(on_network(areas[0]), ()):
                extra[here] = [
                    Move(
                        here, goal, "delivery", STEP + (explorer.age(item) if item else DOUBTFUL), to_host=meaning.host,
                        network=meaning.network, interfaces=(item,) if item else (), address=meaning.address.text,
                        doubts=() if item else ("No recorded host has this address. Only the way to its network is known.",),
                    )
                ]  # fmt: skip
        moves = dict(explored.moves)
        for node, more in extra.items():
            if node in moves:
                moves[node] = [*moves[node], *more]
        return Explored(moves, places), [goal]

    def _freshest(self, explorer: Explorer, held: InterfaceFact) -> InterfaceFact:
        """The same address can be recorded more than once for a host."""
        same = [i for i in self.facts.interfaces_of[held.host] if (i.network, i.address) == (held.network, held.address)]
        return min(same, key=explorer.age)

    @staticmethod
    def _port_goals(explored: Explored, meaning: Meaning, asked: Optional[tuple[int, str]]) -> list[Node]:
        if meaning.host is None and meaning.address is None:
            return []
        found = []
        for node in explored.moves:
            if node[0] != "port" or (asked is not None and node[3:] != asked):
                continue
            _, host, address, _, _ = node
            if meaning.address is None:
                fits = host == meaning.host
            else:
                fits = address == meaning.address and host == meaning.host
            if fits:
                found.append(node)
        return found

    @staticmethod
    def _leads_to_port(path: list[Move], meaning: Meaning) -> bool:
        """Whether a route to a port is one to what was asked about."""
        if meaning.address is None:
            # A port of a host that was already reached on the way is no other way to it.
            return not any(m.target[0] in ("at", "facing") and m.target[1] == meaning.host for m in path)
        # A forward to an address says nothing about the same address elsewhere.
        if meaning.network is None:
            return True
        last = path[-1]
        return last.network in (None, meaning.network) or last.kind not in (None, "delivery")

    def _interpret(
        self,
        start: tuple[str, str],
        place: RoutePlace,
        meaning: Meaning,
        areas: list[Area],
        extra: Optional[Area],
        ready: tuple[Explorer, Explored],
        asked: Optional[tuple[int, str]],
        count: int,
    ) -> Interpretation:
        explorer, explored = ready
        explainer = Explainer(explorer)
        whole, goals = self._goals(explorer, explored, meaning, areas)
        # A network is where the route starts, so going back to it is a detour, and
        # starting at the destination is no answer.
        avoid = frozenset({start[1], meaning.host} if start[0] == "network" else ())
        regions = None
        if meaning.host is None and meaning.address is None and areas[0].network in self.facts.parts_of:
            regions = Regions(explorer, areas[0])
        if regions is None:
            paths = best_routes(whole, goals, count, avoid=avoid)
        else:
            # A route to more of it is the better one, so look further than what is shown.
            paths = best_routes(whole, goals, 4 * count, avoid=avoid, accept=lambda p: bool(regions.covered_by(p)))
            paths.sort(key=lambda p: (_doubtful(p), regions.missing_from(p) is not None))
            paths = paths[:count]
        single = best_routes(
            explored, self._port_goals(explored, meaning, asked), count, avoid=avoid,
            accept=lambda p: self._leads_to_port(p, meaning),
        )  # fmt: skip
        if asked is None:
            # One port is no way to the host, so it only comes after those that are.
            paths = (paths + single)[:count]
        else:
            paths = sorted(paths + single, key=_doubtful)[:count]
        routes = [explainer.route(path, place, regions.missing_from(path) if regions else None) for path in paths]
        outcome: Outcome = routes[0].outcome if routes else "unreachable"
        split = None
        if regions is not None and routes:
            outcome, _, split = self._network(regions, self._survey(explorer, explored))
            if outcome == "reachable" and routes[0].outcome != "reachable":
                split = f"The records give complete routes that together lead to all of {meaning.label}."
        if asked is not None and outcome == "port_only":
            # The very port asked for, so what is left to say is whether the tunnels hold.
            outcome = "uncertain" if any(step.doubts for step in routes[0].steps) else "reachable"

        aiming = Explorer(self.facts, self.now, extra=extra, aim=areas, protocol=asked[1] if asked else None)
        attempts = aiming.explore(start)
        tried, goals = self._goals(aiming, attempts, meaning, areas)
        goals += self._port_goals(attempts, meaning, asked)
        near = best_routes(
            tried, goals, 4 * _UNAVAILABLE, blocked=True, limit=3000, avoid=avoid,
            accept=lambda p: p[-1].target[0] != "port" or self._leads_to_port(p, meaning),
        )  # fmt: skip
        usable = {signature(path) for path in paths}
        if outcome not in ("unreachable", "port_only"):
            # That a port forward is no more than that matters only without a better way.
            near = [path for path in near if not any(m.block and m.block.code == "single_port_only" for m in path)]
        near = self._closest([path for path in near if signature(path) not in usable])
        if outcome != "unreachable" and near and len({m.block.message for m in near[0] if m.block}) > 1:
            near = []
        told = Explainer(aiming)
        unavailable = [told.route(path, place) for path in near]
        reasons: list[RouteReason] = []
        if outcome in ("unreachable", "port_only"):
            seen: set[str] = set()
            for path in near:
                for move in path:
                    if move.block is not None and move.block.message not in seen:
                        seen.add(move.block.message)
                        reasons.append(reason_of(move.block))
            if not reasons and outcome == "unreachable":
                reasons = self._no_lead(start, meaning, areas)
        return Interpretation(
            label=meaning.label, host_id=meaning.host, network_id=meaning.network,
            address=meaning.address.text if meaning.address else None, outcome=outcome,
            summary=split or self._sum_up(outcome, routes, place.name, meaning.label, reasons),
            routes=routes, unavailable=unavailable, reasons=reasons,
        )  # fmt: skip

    @staticmethod
    def _closest(paths: list[list[Move]]) -> list[list[Move]]:
        """Those with the fewest things in the way, one for each set of obstacles."""
        if not paths:
            return []
        obstacles = [[m.block.message for m in path if m.block] for path in paths]
        fewest = min(len(set(o)) for o in obstacles)
        kept: dict[frozenset[str], list[Move]] = {}
        for path, blocks in zip(paths, obstacles):
            if len(set(blocks)) == fewest:
                kept.setdefault(frozenset(blocks), path)
        return list(kept.values())[:_UNAVAILABLE]

    def _no_lead(self, start: tuple[str, str], meaning: Meaning, areas: list[Area]) -> list[RouteReason]:
        """Nothing even comes close, so say what is missing from the records."""
        kind, id_ = start
        name = self._place(kind, id_).name
        found = []
        if kind == "host" and not self.facts.table[id_] and not self.facts.tunnels_from.get(id_):
            found.append(
                RouteReason(
                    code="source_isolated", message=f"No network, route or tunnel is recorded for {name}, so nothing leads out of it.",
                    remedy=f"Record an interface of {name}, or a tunnel that starts there.", refs=[RouteRef(type="host", id=id_)],
                    actions=[act.interface(name, host=id_), act.tunnel(f"Record a tunnel from {name}", source=id_)],
                )
            )  # fmt: skip
        elif kind == "network" and not self.facts.members_of.get(id_):
            found.append(
                RouteReason(
                    code="source_isolated", message=f"No host is recorded on {name}, so nothing shows what it can reach.",
                    remedy="Record the interfaces of hosts on it.", refs=[RouteRef(type="network", id=id_)],
                    actions=[act.interface(None, network=id_)],
                )
            )  # fmt: skip
        if not areas:
            who = self.facts.hosts[meaning.host].name if meaning.host else meaning.label
            loose = self.facts.interfaces_of.get(meaning.host or "")
            found.append(
                RouteReason(
                    code="destination_not_located",
                    message=f"{who} has an address, but the network it is on is not recorded."
                    if loose
                    else f"No network or tunnel is recorded for {who}, so where it is is not known.",
                    remedy=f"Record which network {who} is attached to.",
                    refs=[RouteRef(type="host", id=meaning.host)] if meaning.host else [],
                    actions=[act.edit_interface(i, f"Place {i.address.text} on its network") for i in (loose or [])[:3]]
                    or [act.interface(who, host=meaning.host)],
                )
            )
        for area in areas:
            network = self.facts.networks[area.network]
            others = [
                h for h in dict.fromkeys(m.host for m in self.facts.members_of.get(area.network, ()))
                if h != meaning.host and h != id_
            ]  # fmt: skip
            refs = [RouteRef(type="network", id=network.id)]
            if not others:
                found.append(
                    RouteReason(
                        code="no_way_into_network", message=f"No other recorded host is attached to {network.name}, and no route leads there.",
                        remedy="Record the interface of a pivot on that network.", refs=refs,
                        actions=[act.interface(None, network=network.id)],
                    )
                )  # fmt: skip
                continue
            names = ", ".join(self.facts.hosts[h].name for h in others[:3])
            more = f" and {len(others) - 3} more" if len(others) > 3 else ""
            found.append(
                RouteReason(
                    code="no_path_to_pivot",
                    message=f"{names}{more} {'is' if len(others) == 1 else 'are'} attached to {network.name}, but no recorded tunnel or route leads from {name} through {'it' if len(others) == 1 else 'any of them'}.",
                    remedy="Record the tunnel or route that leads through one of them.",
                    refs=refs + [RouteRef(type="host", id=h) for h in others[:3]],
                    actions=[
                        act.tunnel(f"Record a tunnel to {self.facts.hosts[h].name}", source=id_ if kind == "host" else None, target=h)
                        for h in others[:3]
                    ]
                    + ([act.route("Record a route", id_, network.cidr, network=network.id)] if kind == "host" else []),
                )
            )
        return found

    @staticmethod
    def _sum_up(outcome: Outcome, routes: list[ExplainedRoute], source: str, target: str, reasons: list[RouteReason]) -> str:
        if outcome == "unreachable":
            return reasons[0].message if reasons else f"Nothing recorded leads from {source} to {target}."
        steps = routes[0].steps
        if not steps:
            return f"{source} and {target} are the same place."
        if outcome == "port_only":
            ports = ", ".join(dict.fromkeys(r.port for r in routes if r.port))
            doubt = next((step.doubts[0] for step in steps if step.doubts), "")
            return f"Only {ports} on {target} can be reached. The rest of it cannot. {doubt}".strip()
        if outcome == "uncertain":
            doubt = next((step.doubts[0] for step in steps if step.doubts), "")
            return f"A route is recorded, but may not work now. {doubt}".strip()
        return f"The records give a complete route in {len(steps)} step{'s' if len(steps) > 1 else ''}."

    # -- everything at once ----------------------------------------------------

    def _survey(self, explorer: Explorer, explored: Explored) -> dict[Node, Found]:
        """What the best route to every place rests on. Ports are places too."""
        explainer = Explainer(explorer)
        known: dict[Node, Found] = {START: Found(True, None, ())}
        # Positions come nearest first, so the one before is always done already.
        for node, move in tree(explored).items():
            if move is None:
                continue
            found = known[move.source]
            if move.kind is not None:
                own = explainer.standing(move)
                found = Found(
                    found.certain and not explainer.doubts(move),
                    own if found.trust is None else _weaker(found.trust, own),
                    (*found.tunnels, move.tunnel.id) if move.tunnel else found.tunnels,
                )
            known[node] = found
            if node[0] in ("at", "arrived", "on"):
                # The first way to a place is the best one, whatever protocol it leaves.
                known.setdefault(node[:-1], found)
        return known

    def _network(self, regions: Regions, known: dict[Node, Found]) -> tuple[Outcome, Optional[Found], Optional[str]]:
        """A network some table splits is only reached when every part of it is."""
        ways = [(area, known.get(on_network(area))) for area in regions.areas]
        there = [(area, way) for area, way in ways if way is not None]
        if not there:
            return "unreachable", None, None
        weakest_way = there[0][1]
        for _, way in there[1:]:
            a, b = weakest_way.trust, way.trust
            trust = _weaker(a, b) if a is not None and b is not None else a or b
            weakest_way = Found(weakest_way.certain and way.certain, trust, weakest_way.tunnels)
        name = self.facts.networks[regions.areas[0].network].name
        lacking = regions.describe([area for area, way in ways if way is None])
        doubtful = regions.describe([area for area, way in there if not way.certain])
        if lacking is not None:
            sure = [area for area, way in there if way.certain]
            if not sure:
                return "uncertain", weakest_way, f"At most a part of {name} can be reached, and not for certain. No route leads to {lacking}."
            more = f" Whether {doubtful} can be is uncertain." if doubtful else ""
            return "partial", weakest_way, f"Only part of {name} can be reached. No route leads to {lacking}.{more}"
        if doubtful is not None:
            some = any(way.certain for _, way in there)
            said = f"A route is recorded for all of {name}, but the one to {doubtful} may not work now." if some else None
            return "uncertain", weakest_way, said
        return "reachable", weakest_way, None

    def reach(self, source: str) -> RouteReach:
        start, place = self._source(source)
        explorer = Explorer(self.facts, self.now)
        known = self._survey(explorer, explorer.explore(start))
        ports: dict[str, list[Node]] = defaultdict(list)
        for node in known:
            if node[0] == "port" and node[1] is not None:
                ports[node[1]].append(node)

        def item(id_: str, outcome: Outcome, found: Optional[Found], open_: Optional[list[str]] = None) -> ReachItem:
            if found is None:
                return ReachItem(id=id_, outcome="unreachable")
            trust = found.trust
            return ReachItem(
                id=id_, outcome=outcome, certain=found.certain, basis=trust.basis if trust else None,
                freshness=trust.freshness if trust else None, as_of=trust.as_of if trust else None,
                tunnel_ids=list(found.tunnels), ports=open_ or [],
            )  # fmt: skip

        def host(id_: str) -> ReachItem:
            found = known.get(arrived(id_))
            if found is not None or id_ not in ports:
                return item(id_, "reachable" if found and found.certain else "uncertain", found)
            sure: dict[str, bool] = {}
            for node in ports[id_]:
                name = port_name(Forward(node[3], node[4]) if node[3] else None)
                sure[name] = sure.get(name, False) or known[node].certain
            best = known[ports[id_][0]]
            return item(id_, "port_only", Found(all(sure.values()), best.trust, best.tunnels), list(sure))

        def network(id_: str, area: Area) -> ReachItem:
            if id_ in self.facts.parts_of:
                outcome, found, _ = self._network(Regions(explorer, area), known)
                return item(id_, outcome, found)
            found = known.get(on_network(area))
            return item(id_, "reachable" if found and found.certain else "uncertain", found)

        return RouteReach(
            source=place,
            hosts=[host(id_) for id_ in self.facts.hosts],
            networks=[network(id_, areas[0]) for id_, areas in self.facts.areas_of.items()],
        )

    # -- from host to host, as the first version of the API asks ------------------

    def _explored(self, host: str) -> Explored:
        self._place("host", host)
        return Explorer(self.facts, self.now).explore(("host", host))

    def reachable_hosts(self, source: str) -> list[str]:
        return sorted(place[1] for place in self._explored(source).places if place[0] == "arrived")

    def host_routes(self, source: str, target: str, count: int) -> list[RouteAlternative]:
        self._place("host", target)
        explored = self._explored(source)
        return [self._hops(source, path) for path in best_routes(explored, explored.places.get(arrived(target), []), count)]

    def why_not(self, source: str, target: str) -> str:
        found = self.trace(f"host:{source}", f"host:{target}", count=1).interpretations[0]
        return " ".join(r.message for r in found.reasons) if found.outcome != "port_only" else found.summary

    def _hops(self, source: str, path: list[Move]) -> RouteAlternative:
        hops: list[RouteHop] = []
        here, cost, network = source, 0.0, None
        for move in path:
            cost += move.cost / _COST_UNIT
            network = move.network or network
            if move.to_host is None:
                continue
            tunnel = move.tunnel
            hops.append(
                RouteHop(
                    source_host_id=here, target_host_id=move.to_host, tunnel_id=tunnel.id if tunnel else None,
                    state=tunnel.state.value if tunnel else None, network_id=None if tunnel else network, cost=round(cost, 3),
                )
            )  # fmt: skip
            here, cost, network = move.to_host, 0.0, None
        return RouteAlternative(
            nodes=[source, *(hop.target_host_id for hop in hops)],
            hops=hops,
            total_cost=round(sum(hop.cost for hop in hops), 3),
        )

    def weak_points(self, source: str, targets: list[str]) -> SinglePointsOfFailureResponse:
        """Hosts and tunnels whose loss alone cuts some target off.

        Anything that every route needs is on the best route, so only what is on
        the best routes has to be tried.
        """
        explored = self._explored(source)
        into = tree(explored)
        wanted = list(dict.fromkeys(targets))
        ends = explored.places
        # The tree has the nearest positions first.
        best: dict[Node, Node] = {}
        for node in into:
            if node[0] == "arrived":
                best.setdefault(node[:-1], node)
        hosts: dict[str, set[str]] = defaultdict(set)
        tunnels: dict[str, set[str]] = defaultdict(set)
        for target in wanted:
            if arrived(target) not in best:
                continue
            for move in path_to(into, best[arrived(target)]):
                for host in (move.host, move.to_host):
                    if host is not None and host not in (source, target):
                        hosts[host].add(target)
                if move.tunnel is not None:
                    tunnels[move.tunnel.id].add(target)
        lost_hosts = []
        for host in sorted(hosts):
            left = reached_without(explored, lambda m, h=host: m.host == h or m.to_host == h)  # type: ignore[misc]
            lost = sorted(t for t in hosts[host] if left.isdisjoint(ends[arrived(t)]))
            if lost:
                lost_hosts.append(SpofHostResult(host_id=host, affected_destination_host_ids=lost))
        lost_tunnels = []
        for id_ in sorted(tunnels):
            tunnel = self.facts.tunnels[id_]
            left = reached_without(explored, lambda m, t=tunnel: m.tunnel is t)  # type: ignore[misc]
            lost = sorted(t for t in tunnels[id_] if left.isdisjoint(ends[arrived(t)]))
            if lost:
                lost_tunnels.append(
                    SpofTunnelResult(
                        tunnel_id=id_, source_host_id=tunnel.source, target_host_id=tunnel.target or "",
                        affected_destination_host_ids=lost,
                    )
                )  # fmt: skip
        return SinglePointsOfFailureResponse(
            source_host_id=source,
            already_unreachable_destination_host_ids=sorted(t for t in wanted if arrived(t) not in best),
            single_point_of_failure_hosts=lost_hosts,
            single_point_of_failure_tunnels=lost_tunnels,
        )


def _doubtful(path: list[Move]) -> bool:
    return sum(move.cost for move in path) >= DOUBTFUL


def _weaker(a: Standing, b: Standing) -> Standing:
    dates = [s.as_of for s in (a, b) if s.as_of]
    return Standing(
        max(a.basis, b.basis, key=BASIS_ORDER.index),
        max(a.freshness, b.freshness, key=FRESHNESS_ORDER.index),
        min(dates) if dates else None,
    )
