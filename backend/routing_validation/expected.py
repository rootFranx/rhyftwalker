"""The answers the engine should give, worked out by the simulator alone."""
from collections.abc import Iterable
from typing import Optional

from routing_validation.records import Records
from routing_validation.simulator import BOTH, Address, Simulator, ports_of


class Expected:
    def __init__(self, records: Records, *, host: Optional[str] = None, network: Optional[str] = None, explain: bool = False) -> None:
        self.records = records
        self.sure, self.maybe = (
            Simulator(records, certain=certain, source=host, source_network=network, explain=explain)
            for certain in (True, False)
        )

    @staticmethod
    def _grade(sure: bool, maybe: bool) -> str:
        return "reachable" if sure else "uncertain" if maybe else "unreachable"

    def host(self, host: str, port: Optional[int] = None, protocol: Optional[str] = None) -> str:
        """A single port only counts as reaching the host if it is the one asked for."""

        def reached(run: Simulator) -> bool:
            if any((host, p) in run.arrived for p in ([protocol] if port and protocol else BOTH)):
                return True
            return port is not None and any((p.host, p.port, p.protocol) == (host, port, protocol) for p in run.ports)

        found = self._grade(reached(self.sure), reached(self.maybe))
        return "port_only" if found == "unreachable" and port is None and self.ports(host) else found

    def ports(self, host: str) -> set[str]:
        return ports_of(self.maybe.ports, host)

    def certain(self, host: str) -> bool:
        """Whether nothing is in doubt: about the route, or about every single port there is."""
        found = self.host(host)
        return found == "reachable" or (found == "port_only" and self.ports(host) == ports_of(self.sure.ports, host))

    def addresses(self, network: str) -> list[Address]:
        return [a for a in self.maybe.probes[network] if a in self.maybe.range[network]]

    def sent_to(self, network: str, address: Address, protocols: Iterable[str] = BOTH) -> str:
        """Whether anything can be sent to an address of a network, taken or not."""
        protocols = tuple(protocols)
        return self._grade(*(any((network, address, p) in run.on for p in protocols) for run in (self.sure, self.maybe)))

    def network(self, network: str, protocols: Iterable[str] = BOTH) -> str:
        """All of it, some of it, or none."""
        protocols = tuple(protocols)
        grades = {self.sent_to(network, address, protocols) for address in self.addresses(network)}
        if len(grades) == 1:
            return grades.pop()
        return "partial" if {"reachable", "unreachable"} <= grades else "uncertain"

    def address(self, address: Address, network: Optional[str], host: Optional[str]) -> str:
        """An address on one network, held by one host or by nobody recorded."""
        if host is None:
            there = network is not None and any((network, address, p) in self.maybe.on for p in BOTH)
            found = self._grade(False, there)
        else:
            found = self._grade(*(any((host, network, address, p) in run.answers for p in BOTH) for run in (self.sure, self.maybe)))
        open_ = any(p[:3] == (host, network, address) for p in self.maybe.ports)
        return "port_only" if found == "unreachable" and open_ else found
