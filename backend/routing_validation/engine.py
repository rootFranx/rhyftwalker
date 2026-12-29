"""Puts the records in front of the application's route engine.

The only file here that imports `app`. It fills in what the application reads
from its database, and lets the application interpret it.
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
from app.schemas.route import Interpretation, RouteReach, SinglePointsOfFailureResponse
from routing_validation.records import Records

NOW = datetime(2026, 1, 10, 12, 0, tzinfo=timezone.utc)
JUST_NOW, LONG_AGO = NOW - timedelta(minutes=1), NOW - timedelta(days=3)


def _trust(seen: Optional[datetime]) -> Trust:
    return Trust("tool" if seen else "manual", LONG_AGO, seen, None, confirmed=seen is None)


class AskedEngine:
    """The application's answers for one set of records."""

    def __init__(self, records: Records) -> None:
        facts = Facts(
            {id_: HostFact(id_, id_, hostname) for id_, hostname in records.hosts.items()},
            {id_: NetworkFact(id_, cidr, id_, range_of(cidr)) for id_, cidr in records.networks.items()},
            needs={t.id: list(t.needs) for t in records.tunnels},
        )
        for i in records.interfaces:
            address = address_of(i.address)
            assert address is not None, i
            facts.interfaces.append(InterfaceFact(i.id, i.host, i.network, address, i.name, _trust(LONG_AGO if i.old else None)))
        for t in records.tunnels:
            type_, technology = TunnelType(t.kind), TunnelTechnology(t.technology)
            capability = _capability(type_, technology, bool(t.port or t.leads_to))
            facts.tunnels[t.id] = TunnelFact(
                t.id, t.source, t.target, type_, technology, TunnelState(t.state), LONG_AGO if t.old else JUST_NOW, None,
                t.listens, t.port, t.protocol, t.leads_to, _trust(JUST_NOW if t.by_tool else None), capability,
                parse_forward(t.leads_to, t.protocol) if capability is Capability.PORT else None,
            )  # fmt: skip
        for e in records.entries:
            facts.entries.append(
                EntryFact(
                    e.id, e.host, e.destination, range_of(e.destination), address_of(e.gateway) if e.gateway else None,
                    e.interface, e.metric, e.network, e.tunnel, _trust(LONG_AGO if e.old else JUST_NOW), e.protocol,
                )
            )  # fmt: skip
        facts.__post_init__()  # Indexes what was filled in since.
        self.facts = facts
        self._engine = Engine(facts, NOW)

    def trace(self, source: str, destination: str, **options: Any) -> list[Interpretation]:
        return self._engine.trace(source, destination, **options).interpretations

    def reach(self, source: str) -> RouteReach:
        return self._engine.reach(source)

    def reachable_hosts(self, host: str) -> set[str]:
        return set(self._engine.reachable_hosts(host))

    def weak_points(self, host: str, targets: list[str]) -> SinglePointsOfFailureResponse:
        return self._engine.weak_points(host, targets)
