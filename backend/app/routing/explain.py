"""A path in words, with the evidence for every step."""
import hashlib
from typing import Any, Optional

from app.models.tunnel import TunnelState
from app.routing import actions as act
from app.routing.explore import Block, Explorer, Move
from app.routing.facts import Capability, Forward, TunnelFact
from app.routing.policy import Basis, Freshness, Standing, weakest
from app.routing.search import signature
from app.schemas.action import Action
from app.schemas.route import (
    ExplainedRoute,
    Outcome,
    RouteEvidence,
    RoutePlace,
    RouteReason,
    RouteRef,
    RouteStep,
)


def reason_of(block: Block) -> RouteReason:
    refs = [RouteRef.model_validate({"type": type_, "id": id_}) for type_, id_ in block.refs]
    return RouteReason(code=block.code, message=block.message, remedy=block.remedy, refs=refs, actions=list(block.actions))


def port_name(forward: Optional[Forward]) -> str:
    return f"{forward.protocol}/{forward.port}" if forward else "a port nobody recorded"


class Explainer:
    def __init__(self, explorer: Explorer) -> None:
        self.explorer, self.facts = explorer, explorer.facts

    # -- places -----------------------------------------------------------

    def host(self, id_: str) -> RoutePlace:
        return RoutePlace(type="host", id=id_, name=self.facts.hosts[id_].name)

    def network(self, id_: str) -> RoutePlace:
        return RoutePlace(type="network", id=id_, name=self.facts.networks[id_].name)

    def _destination(self, move: Move) -> RoutePlace:
        if move.to_host is not None:
            return self.host(move.to_host)
        if move.kind == "delivery":
            return RoutePlace(type="address", id=None, name=move.address or "")
        return self.network(move.target[1])

    # -- how far a step can be trusted --------------------------------------

    def standing(self, move: Move) -> Standing:
        parts = [self.explorer.standing(record) for record in (*move.interfaces, move.entry) if record is not None]
        if move.tunnel is not None:
            parts.append(self.explorer.standing_of_tunnel(move.tunnel))
        if not parts:
            return Standing(Basis.UNKNOWN, Freshness.UNDATED, None)
        found = weakest(parts)
        if move.inferred and found.basis is not Basis.UNKNOWN:
            return Standing(Basis.INFERRED, found.freshness, found.as_of)
        return found

    def doubts(self, move: Move) -> list[str]:
        """Why a step may not hold at the moment. A step without any is taken as it is recorded."""
        found = list(move.doubts)
        tunnel = move.tunnel
        if tunnel is not None and tunnel.state is not TunnelState.DISCONNECTED:
            if tunnel.state is TunnelState.UNKNOWN:
                found.append("Whether this tunnel is up is not known.")
            elif self.explorer.standing_of_tunnel(tunnel).stale:
                found.append("The last report that this tunnel is up is out of date.")
            if tunnel.state is TunnelState.REACHABLE:
                found.append("The far end answers, but nothing confirms that this tunnel carries traffic.")
            needed = self.facts.down_below(tunnel)
            if needed is not None:
                found.append(f"It is recorded as needing the {self._tunnel(needed)}, which is disconnected.")
        if move.entry is not None and self.explorer.standing(move.entry).stale:
            found.append(f"The route {move.entry.name} has not been seen for a while.")
        found += [
            f"The address {item.address.text} on {self.facts.hosts[item.host].name} has not been seen for a while."
            for item in move.interfaces
            if self.explorer.standing(item).stale
        ]
        if move.inferred:
            found += move.assumptions
        return found

    def settling(self, move: Move, onward: list[Move]) -> list[Action]:
        """What the operator can record to settle those doubts, on the way to where the `onward` steps lead."""
        found: list[Action] = []
        tunnel = move.tunnel
        if tunnel is not None and tunnel.state is not TunnelState.DISCONNECTED:
            if tunnel.state is not TunnelState.CONNECTED or self.explorer.standing_of_tunnel(tunnel).stale:
                found.append(act.report_state(tunnel))
            needed = self.facts.down_below(tunnel)
            if needed is not None:
                found.append(act.report_state(needed, "Report the state of the other tunnel"))
            if move.entry is None and move.inferred:
                into = self._bound_for(onward)
                cidr = self.facts.networks[into].cidr if into else None
                found.append(act.route("Record the route into it", tunnel.source, cidr, tunnel=tunnel.id, network=into))
            elif move.entry is None and move.doubts and tunnel.capability is Capability.UNSTATED:
                found.append(act.edit_tunnel(tunnel, "Say what kind it is"))
        if move.kind == "beyond" and move.host is not None:
            found.append(act.interface(self.facts.hosts[move.host].name, host=move.host, network=move.network))
        elif move.entry is not None and (move.doubts or self.explorer.standing(move.entry).stale):
            found.append(act.edit_route(move.entry))
        return found

    @staticmethod
    def _bound_for(onward: list[Move]) -> Optional[str]:
        """The network the traffic is addressed to. A tunnel that opens connections itself sends new traffic."""
        network = None
        for move in onward:
            if move.tunnel is not None and move.tunnel.capability in (Capability.PROXY, Capability.PORT):
                break
            network = move.network or network
        return network

    # -- words --------------------------------------------------------------

    def _tunnel(self, tunnel: TunnelFact) -> str:
        far = self.facts.hosts[tunnel.target].name if tunnel.target else "no recorded host"
        return f"{tunnel.kind} tunnel from {self.facts.hosts[tunnel.source].name} to {far}"

    def _summary(self, move: Move) -> str:
        host = self.facts.hosts[move.host].name if move.host else ""
        to = self._destination(move).name
        if move.kind == "tunnel" and move.tunnel is not None:
            kind = move.tunnel.kind
            if move.tunnel.capability is Capability.PORT:
                lands = f"to {move.tunnel.forwards_to}" if move.tunnel.forwards_to else "to a place nobody recorded"
                return f"{host} forwards one port {lands}, from {to}, by {kind}."
            if move.entry is not None:
                return f"{host} routes {move.entry.destination} into the {kind} tunnel to {to}."
            if move.tunnel.capability is Capability.PROXY:
                return f"Connections made through the {kind} tunnel on {host} come out at {to}."
            return f"The {kind} tunnel on {host} leads to {to}."
        if move.kind == "gateway" and move.entry is not None:
            over = f" over {self.facts.networks[move.network].name}" if move.network else ""
            return f"{host} sends {move.entry.destination} to its gateway {move.address}{over}."
        if move.kind == "beyond":
            return f"{host} passes it on to {to}."
        if move.kind == "attached":
            item = move.interfaces[0] if move.interfaces else None
            if item is None:
                return f"{host} is routed straight onto {to}."
            return f"{host} is attached to {to} as {item.address.text}{f' on {item.name}' if item.name else ''}."
        network = self.facts.networks[move.network].name if move.network else "the network"
        if move.kind == "member":
            return f"Starts at {to}, which is on {network} as {move.address}."
        if move.to_host is None:
            return f"{move.address} is on {network}. No host is recorded there."
        return f"{to} has the address {move.address} on {network}."

    def _restrictions(self, move: Move) -> list[str]:
        found = []
        tunnel = move.tunnel
        if tunnel is not None:
            if tunnel.capability is Capability.PROXY:
                found.append("TCP only, from programs that use the SOCKS proxy. No ping.")
            elif tunnel.capability is Capability.PORT:
                found.append(f"{port_name(tunnel.forward)} only. Nothing else gets through.")
            elif move.entry is not None:
                found.append(f"Only addresses in {move.entry.destination}.")
        if move.entry is not None and move.entry.protocol is not None and move.kind != "beyond":
            found.append(f"The route {move.entry.name} only lets {move.entry.protocol.upper()} through.")
        if tunnel is not None:
            if tunnel.listener_port and tunnel.capability in (Capability.PROXY, Capability.PORT):
                where = tunnel.listener_address or "an address nobody recorded"
                found.append(f"Entered at {where}, port {tunnel.listener_port}, on {self.facts.hosts[tunnel.source].name}.")
        if move.part is not None:
            found.append(f"Covers only part of the network: {move.part}.")
        return found

    def _evidence(self, move: Move) -> list[RouteEvidence]:
        def item(type_: str, record: Any, label: str, standing: Standing) -> RouteEvidence:
            return RouteEvidence.model_validate(
                {
                    "type": type_, "id": record.id, "label": label, "source": record.trust.source,
                    "basis": standing.basis, "freshness": standing.freshness, "as_of": standing.as_of,
                }
            )  # fmt: skip

        found = []
        if move.tunnel is not None:
            label = f"{self._tunnel(move.tunnel)}, {move.tunnel.state.value}"
            found.append(item("tunnel", move.tunnel, label, self.explorer.standing_of_tunnel(move.tunnel)))
        if move.entry is not None:
            label = f"route {move.entry.name} on {self.facts.hosts[move.entry.host].name}"
            found.append(item("route", move.entry, label, self.explorer.standing(move.entry)))
        for one in move.interfaces:
            label = f"{one.address.text} on {self.facts.hosts[one.host].name}{f', {one.name}' if one.name else ''}"
            found.append(item("interface", one, label, self.explorer.standing(one)))
        return found

    # -- whole routes ---------------------------------------------------------

    def step(self, move: Move, origin: RoutePlace, onward: list[Move]) -> RouteStep:
        standing = self.standing(move)
        assert move.kind is not None
        return RouteStep.model_validate(
            {
                "kind": move.kind,
                "origin": origin,
                "to": self._destination(move),
                "summary": self._summary(move),
                "network_id": move.network,
                "tunnel_id": move.tunnel and move.tunnel.id,
                "route_id": move.entry and move.entry.id,
                "interface_ids": [item.id for item in move.interfaces],
                "capability": move.tunnel and move.tunnel.capability.value,
                "tunnel_state": move.tunnel and move.tunnel.state.value,
                "basis": standing.basis,
                "freshness": standing.freshness,
                "as_of": standing.as_of,
                "evidence": self._evidence(move),
                "restrictions": self._restrictions(move),
                "assumptions": [] if move.inferred else list(move.assumptions),
                "doubts": self.doubts(move),
                "actions": [] if move.block else self.settling(move, onward),
                "blocked": reason_of(move.block) if move.block else None,
            }
        )

    def outcome(self, path: list[Move]) -> Outcome:
        if any(move.block for move in path):
            return "unreachable"
        if path and path[-1].target[0] == "port":
            return "port_only"
        if any(self.doubts(move) for move in path):
            return "uncertain"
        return "reachable"

    def route(self, path: list[Move], source: RoutePlace, missing: Optional[str] = None) -> ExplainedRoute:
        """`missing` says which part of a network this route does not lead to."""
        moves = [move for move in path if move.kind]
        steps: list[RouteStep] = []
        for number, move in enumerate(moves, 1):
            steps.append(self.step(move, steps[-1].to if steps else source, moves[number:]))
        outcome = self.outcome(path)
        if missing is not None and steps:
            steps[-1].restrictions.append(missing)
            outcome = "partial" if outcome == "reachable" else outcome
        trust = weakest([self.standing(move) for move in moves]) if moves else Standing(Basis.CONFIGURED, Freshness.UNDATED, None)
        carried = [move.tunnel.capability for move in moves if move.tunnel]
        end = path[-1].target if path else None
        port = None
        carries = "Any traffic"
        if end is not None and end[0] == "port":
            port = port_name(Forward(end[3], end[4]) if end[3] else None)
            carries = f"Only {port}"
        elif Capability.PROXY in carried or Capability.PORT in carried:
            carries = "TCP connections only"
        elif only := next((move.entry.protocol for move in moves if move.entry and move.entry.protocol), None):
            carries = f"{only.upper()} only"
        elif Capability.UNSTATED in carried:
            carries = "Not recorded"
        key = hashlib.sha256(repr(signature(path)).encode()).hexdigest()[:16]
        return ExplainedRoute(
            key=key, outcome=outcome, steps=steps, basis=trust.basis, freshness=trust.freshness,
            as_of=trust.as_of, carries=carries, port=port,
        )  # fmt: skip
