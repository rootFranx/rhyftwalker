"""Asks the engine and the simulator the same questions, and reports where they differ."""
import copy
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from random import Random
from typing import Any, Optional

from routing_validation.expected import Expected
from routing_validation.generator import asked_from, generate
from routing_validation.records import Records
from routing_validation.simulator import BOTH, Simulator

#: Anything that answers like `engine.AskedEngine`.
Ask = Callable[[Records], Any]
PORTS = [22, 53, 443, 1080]

EQUAL_ENTRIES = "a part of a network, with equal entries"
NO_NETWORK = "a port at an address without a network"
#: Differences that are understood and were left as they are. They are counted
#: apart and never fail a run. A test fails once one is gone, so it can go here too.
KNOWN = {
    EQUAL_ENTRIES: "A route to a part of a network does not say that its host has two equal entries for that part. "
    "The answer as a whole does say that it is uncertain.",
    NO_NETWORK: "A host has one address twice, once without a network. A port open at it on the recorded network is "
    "also shown for the other. Which is right cannot be told from the records.",
}


@dataclass
class Difference:
    """One answer of the engine that the simulator does not agree with."""

    kind: str
    source: str
    destination: str
    engine: str
    simulator: str
    options: dict[str, Any] = field(default_factory=dict)

    def __str__(self) -> str:
        asked = "".join(f", {k}={v}" for k, v in self.options.items())
        return f"{self.kind}: {self.source} to {self.destination}{asked}\n  engine:    {self.engine}\n  simulator: {self.simulator}"


@dataclass
class Result:
    networks: int = 0
    questions: int = 0
    routes: int = 0
    outcomes: Counter[str] = field(default_factory=Counter)
    #: With the seed and number that make the network again.
    differences: list[tuple[int, int, Difference]] = field(default_factory=list)

    @property
    def new(self) -> list[tuple[int, int, Difference]]:
        return [found for found in self.differences if found[2].kind not in KNOWN]

    def add(self, other: "Result") -> None:
        self.networks += other.networks
        self.questions += other.questions
        self.routes += other.routes
        self.outcomes += other.outcomes
        self.differences += other.differences


class Comparison:
    """Everything asked about one set of records."""

    def __init__(self, records: Records, chance: Random, ask: Ask) -> None:
        self.records, self.chance = records, chance
        self.engine = ask(records)
        self.result = Result(networks=1)
        self.found: list[Difference] = []

    def run(self) -> list[Difference]:
        source = asked_from(self.records, self.chance)
        self.from_host(source)
        self.from_network(self.chance.choice(list(self.records.networks)))
        self.weak_points(source)
        return self.found

    def _same(self, kind: str, source: str, destination: str, engine: object, simulator: object, **options: Any) -> None:
        if engine != simulator:
            self.found.append(Difference(kind, source, destination, str(engine), str(simulator), options))

    def _trace(self, source: str, destination: str, **options: Any) -> list[Any]:
        found: list[Any] = self.engine.trace(source, destination, **options)
        self.result.questions += len(found)
        self.result.outcomes.update(f.outcome for f in found)
        return found

    # -- from a host ---------------------------------------------------------------

    def from_host(self, source: str) -> None:
        expected, start = Expected(self.records, host=source), f"host:{source}"
        reach = self.engine.reach(start)
        reached = {item.id: item for item in reach.hosts}
        listed = self.engine.reachable_hosts(source)
        for host in self.records.hosts:
            if host != source:
                self._host(expected, source, host, reached[host], host in listed)
        for item in reach.networks:
            self._same("reach network", start, f"network:{item.id}", item.outcome, expected.network(item.id))
            self._network(expected, source, item.id)

    def _host(self, expected: Expected, source: str, host: str, item: Any, listed: bool) -> None:
        start, goal = f"host:{source}", f"host:{host}"
        want = expected.host(host)
        [found] = self._trace(start, goal, count=8)
        self._same("trace host", start, goal, found.outcome, want, count=8)
        self._same("reach host", start, goal, item.outcome, want)
        if hasattr(item, "certain"):  # Not in every older version. A test sees to it that this one has it.
            self._same("reach certain", start, goal, item.certain, expected.certain(host))
        if want == "port_only":
            self._same("open ports", start, goal, sorted(item.ports), sorted(expected.ports(host)))
        self._same("reachable hosts", start, goal, listed, want in ("reachable", "uncertain"))
        self._routes(found, source, host, None, {"count": 8})
        if found.routes:
            [first] = self._trace(start, goal, count=1)
            self._same("fewer routes asked for", start, goal, first.outcome, want, count=1)
        for protocol in ("tcp", "udp"):
            port, count = self.chance.choice(PORTS), self.chance.choice([1, 5])
            options: dict[str, Any] = {"port": port, "protocol": protocol, "count": count}
            [found] = self._trace(start, goal, **options)
            self._same(f"trace {protocol} port", start, goal, found.outcome, expected.host(host, port, protocol), **options)
            self._routes(found, source, host, protocol, options)

    def _network(self, expected: Expected, source: str, network: str) -> None:
        start, goal, want = f"host:{source}", f"network:{network}", expected.network(network)
        count = self.chance.choice([1, 5])
        [found] = self._trace(start, goal, count=count)
        self._same("trace network", start, goal, found.outcome, want, count=count)
        for route in found.routes:
            self.result.routes += 1
            does = self._leads_to(expected, self._alone(route, source), network)
            says = "all" if route.outcome == "reachable" else "part"
            if does == "nothing" or (says == "all" and does != "all"):
                kind = "route to network by itself"
                if says == "part" and self._equal_entries(expected, route, network):
                    if self._leads_to(expected, self._alone(route, source, certain=False), network) != "nothing":
                        kind = EQUAL_ENTRIES
                self._same(kind, start, goal, f"{says} of it by {self._way(route)}", does, count=count)
        protocol = self.chance.choice(["tcp", "udp"])
        [found] = self._trace(start, goal, port=53, protocol=protocol)
        self._same(f"trace {protocol} network", start, goal, found.outcome, expected.network(network, [protocol]), port=53, protocol=protocol)

        address = self.chance.choice(expected.addresses(network))
        for found in self._trace(start, str(address)):
            held = f"{address} of {found.host_id} on {found.network_id}"
            want, kind = expected.address(address, found.network_id, found.host_id), "trace address"
            if found.network_id is None and (found.outcome, want) == ("port_only", "unreachable"):
                if any((p.host, p.address) == (found.host_id, address) for p in expected.maybe.ports):
                    kind = NO_NETWORK
            self._same(kind, start, held, found.outcome, want)

    @staticmethod
    def _leads_to(expected: Expected, run: Simulator, network: str) -> str:
        reached = {a for n, a, _ in run.on if n == network}
        there = [a in reached for a in expected.addresses(network)]
        return "all" if all(there) else "part" if any(there) else "nothing"

    @staticmethod
    def _equal_entries(expected: Expected, route: Any, network: str) -> bool:
        """Whether a host on the way has another line in its table that is as good as the one used."""
        used = [(s.origin.id, s.route_id) for s in route.steps if s.route_id]
        return any(
            len(lines := expected.maybe.lines(host, address)) > 1 and entry in [getattr(line, "id", None) for line in lines]
            for host, entry in used
            for address in expected.addresses(network)
        )

    def _routes(self, found: Any, source: str, host: str, protocol: Optional[str], options: dict[str, Any]) -> None:
        """What each route says of itself, apart from what the best of them says of the host."""
        start, goal = f"host:{source}", f"host:{host}"
        if found.outcome == "unreachable" and not found.reasons:
            self._same("says why not", start, goal, "no reason", "a reason", **options)
        doubtful = [bool(any(s.doubts for s in r.steps)) for r in found.routes if protocol or r.port is None]
        self._same("certain routes first", start, goal, doubtful, sorted(doubtful), **options)
        for route in found.routes:
            self.result.routes += 1
            way, alone = self._way(route), self._alone(route, source)
            if route.port is None:
                works = any((host, p) in alone.arrived for p in ([protocol] if protocol else ["tcp", "udp"]))
            else:
                kind, _, number = route.port.partition("/")
                works = any(p.host == host and (str(p.port), p.protocol) == (number, kind) for p in alone.ports) or (
                    not number and any(p.host == host and p.port is None for p in alone.ports)
                )
            self._same("route by itself", start, goal, way, way if works else "does not get there", **options)
            opened = [source, *(s.to.id for s in route.steps if s.capability == "proxy" and not s.route_id)]
            self._same("no circles", start, goal, way, way if len(set(opened)) == len(opened) else f"passes {opened} twice", **options)
            if route.port is None and any(s.capability == "proxy" for s in route.steps):
                self._same("carries", start, goal, route.carries, "TCP connections only", **options)

    def _alone(self, route: Any, source: str, certain: bool = True) -> Simulator:
        """The simulator, limited to the hosts and tunnels of one route."""
        places = [place for step in route.steps for place in (step.origin, step.to)]
        return Simulator(
            self.records, certain=certain and not any(step.doubts for step in route.steps), source=source,
            tunnels={s.tunnel_id for s in route.steps if s.tunnel_id}, hosts={source, *(p.id for p in places if p.type == "host")},
        )  # fmt: skip

    @staticmethod
    def _way(route: Any) -> str:
        return " > ".join([route.steps[0].origin.name, *(f"{s.tunnel_id or s.kind} {s.to.name}" for s in route.steps)]) if route.steps else "stays"

    # -- from a network, and what is lost with one host or tunnel ----------------------

    def from_network(self, network: str) -> None:
        expected, start = Expected(self.records, network=network), f"network:{network}"
        reach = self.engine.reach(start)
        for kind, items, want in (("host", reach.hosts, expected.host), ("network", reach.networks, expected.network)):
            for item in items:
                [found] = self._trace(start, f"{kind}:{item.id}")
                self._same(f"reach {kind} from a network", start, f"{kind}:{item.id}", item.outcome, want(item.id))
                self._same(f"trace {kind} from a network", start, f"{kind}:{item.id}", found.outcome, want(item.id))

    def weak_points(self, source: str) -> None:
        def reached(**limits: Any) -> set[str]:
            return {host for host, _ in Simulator(self.records, certain=False, source=source, **limits).arrived}

        lost: list[str]
        everyone, tunnels = set(self.records.hosts), {t.id for t in self.records.tunnels}
        found = self.engine.weak_points(source, sorted(everyone - {source}))
        before = reached()
        for tunnel in sorted(tunnels):
            lost = next((p.affected_destination_host_ids for p in found.single_point_of_failure_tunnels if p.tunnel_id == tunnel), [])
            self._same("lost with a tunnel", source, tunnel, sorted(lost), sorted(before - reached(tunnels=tunnels - {tunnel})))
        for host in sorted(everyone - {source}):
            lost = next((p.affected_destination_host_ids for p in found.single_point_of_failure_hosts if p.host_id == host), [])
            self._same("lost with a host", source, host, sorted(lost), sorted(before - reached(hosts=everyone - {host}) - {host}))


def check(seed: int, number: int, ask: Ask) -> Result:
    """One random network."""
    records, chance = generate(seed, number)
    comparison = Comparison(records, chance, ask)
    comparison.result.differences = [(seed, number, found) for found in comparison.run()]
    return comparison.result


# -- finding out why ---------------------------------------------------------------


def shrink(records: Records, difference: Difference, ask: Ask) -> Records:
    """The same difference with as few records as possible."""

    def remains(smaller: Records) -> bool:
        return any(
            (d.kind, d.source, d.destination, d.options)
            == (difference.kind, difference.source, difference.destination, difference.options)
            for d in again(smaller, difference, ask)
        )

    if not remains(records):
        return records
    smaller = True
    while smaller:
        smaller = False
        for name in ("entries", "tunnels", "interfaces"):
            for item in list(getattr(records, name)):
                attempt = copy.deepcopy(records)
                setattr(attempt, name, [i for i in getattr(attempt, name) if i.id != item.id])
                attempt.entries = [e for e in attempt.entries if e.tunnel is None or e.tunnel in {t.id for t in attempt.tunnels}]
                if remains(attempt):
                    records, smaller = attempt, True
    used = {difference.source, difference.destination}
    for part in ("hosts", "networks"):
        for id_ in list(getattr(records, part)):
            kind = part[:-1]
            linked = [*(getattr(i, kind) for i in records.interfaces), *(getattr(e, kind) for e in records.entries)]
            linked += [h for t in records.tunnels for h in (t.source, t.target)]
            if id_ in linked or id_ in used or f"{kind}:{id_}" in used:
                continue
            attempt = copy.deepcopy(records)
            del getattr(attempt, part)[id_]
            if remains(attempt):
                records = attempt
    return records


class _Same(Random):
    """Instead of by chance, chooses what was asked when the difference was found."""

    def __init__(self, difference: Difference) -> None:
        super().__init__(0)
        self.wanted = {str(value) for value in (*difference.options.values(), difference.destination.split(" ")[0])}

    def choice(self, seq: Any) -> Any:
        return next((item for item in seq if str(item) in self.wanted), seq[0])


def again(records: Records, difference: Difference, ask: Ask) -> list[Difference]:
    """Asks what gave a difference once more, and what goes with it."""
    comparison = Comparison(records, _Same(difference), ask)
    kind, _, id_ = difference.source.rpartition(":")
    if kind == "network":
        comparison.from_network(id_)
    elif kind == "host":
        comparison.from_host(id_)
    else:
        comparison.weak_points(id_)
    return comparison.found


def diagnose(records: Records, difference: Difference, ask: Ask) -> str:
    """The difference on the smallest network that shows it, with both sides explained."""
    small = shrink(records, difference, ask)
    kind, _, id_ = difference.source.rpartition(":")
    goal = difference.destination.split(" ")[0]
    start = {"network": id_} if kind == "network" else {"host": id_}
    lines = [str(difference), "", "The smallest network found that still shows it:", small.to_json(), ""]
    if kind:
        lines.append("The engine's routes there:")
        for found in ask(small).trace(difference.source, goal, **difference.options):
            lines.append(f"  {found.outcome}: {found.summary}")
            for number, route in enumerate(found.routes, 1):
                lines.append(f"  route {number}, {route.outcome}{f', {route.port}' if route.port else ''}")
                for step in route.steps:
                    lines.append(f"    {step.summary}" + "".join(f"\n      doubt: {d}" for d in step.doubts))
    expected = Expected(small, **start, explain=True)
    if kind and goal.startswith("network:"):
        network = goal.partition(":")[2]
        protocol = difference.options.get("protocol")
        lines.append("The simulator, for each address at which something changes:")
        lines += [f"  {a}: {expected.sent_to(network, a, [protocol] if protocol else BOTH)}" for a in expected.addresses(network)]
    for run, what in ((expected.sure, "what is certain only"), (expected.maybe, "all that may work")):
        lines.append(f"What the simulator did with {what}:")
        lines += [f"  {line}" for line in dict.fromkeys(run.log)]
    return "\n".join(lines)
