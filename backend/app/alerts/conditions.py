"""Looks at the records and says what is wrong, what is well, and what cannot be told.

Nothing is changed here, and nothing remembers what was found last time except
where that is part of the question: whether a route was lost, or never there.
"""
import enum
import uuid
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Optional

from sqlalchemy import Text, cast, select
from sqlalchemy.orm import Session

from app.ingest.reconcile import MODELS, entity_name
from app.models.alert import Alert, AlertKind, AlertStatus
from app.models.host import Host, HostRole, NetworkInterface
from app.models.integration import Integration, IntegrationStatus
from app.models.provenance import EntityType, Observation, ReviewStatus
from app.models.routing import RoutingEntry
from app.models.tunnel import Tunnel, TunnelState
from app.routing.engine import Engine
from app.routing.policy import standing_of_state

#: Which kind of trouble, with which record.
Key = tuple[str, str, uuid.UUID]


class Verdict(enum.Enum):
    TROUBLE = "trouble"
    WELL = "well"
    #: Neither can be said. Whatever was the case is left as it was.
    UNDECIDED = "undecided"


@dataclass
class Finding:
    kind: AlertKind
    subject_type: str
    subject_id: uuid.UUID
    verdict: Verdict
    summary: str = ""
    #: Shown with the alert. `items` are the parts it is made of: one that was
    #: not there before makes it a new occurrence.
    detail: dict[str, Any] = field(default_factory=dict)
    #: To be remembered while all is well.
    remember: Optional[dict[str, Any]] = None

    @property
    def key(self) -> Key:
        return self.kind.value, self.subject_type, self.subject_id


_UP = (TunnelState.CONNECTED, TunnelState.REACHABLE)


def find(session: Session, operation_id: uuid.UUID, known: dict[Key, Alert], now: datetime) -> list[Finding]:
    looking = _Look(session, operation_id, known, now)
    return [
        *looking.lost_tunnels(),
        *looking.silent_tools(),
        *looking.conflicts(),
        *looking.stale_records(),
        *looking.unreachable_hosts(),
    ]


def _count(number: int, one: str) -> str:
    return f"{number} {one}{'' if number == 1 else 's'}"


class _Look:
    def __init__(self, session: Session, operation_id: uuid.UUID, known: dict[Key, Alert], now: datetime) -> None:
        self.session, self.operation_id, self.known, self.now = session, operation_id, known, now
        self.hosts = {
            host.id: host
            for host in session.scalars(
                select(Host).where(Host.operation_id == operation_id, Host.review_status != ReviewStatus.REJECTED)
            )
        }
        self.tunnels = list(
            session.scalars(
                select(Tunnel).where(Tunnel.operation_id == operation_id, Tunnel.review_status != ReviewStatus.REJECTED)
            )
        )

    def _name(self, entity: Any) -> str:
        return entity_name(self.session, entity)

    # -- tunnels ------------------------------------------------------------

    def lost_tunnels(self) -> list[Finding]:
        found = []
        for tunnel in self.tunnels:
            verdict, summary = Verdict.WELL, ""
            detail: dict[str, Any] = {}
            if tunnel.state is TunnelState.DISCONNECTED:
                verdict = Verdict.TROUBLE
                summary = f"The tunnel {self._name(tunnel)} is disconnected."
                detail = {"name": self._name(tunnel), "reported_at": _iso(tunnel.state_updated_at)}
            elif tunnel.state is TunnelState.UNKNOWN:
                verdict = Verdict.UNDECIDED
                detail = {"undecided": "Its state is not known at the moment, so whether it is back cannot be said."}
            found.append(Finding(AlertKind.TUNNEL_LOST, "tunnel", tunnel.id, verdict, summary, detail))
        return found

    # -- tools ----------------------------------------------------------------

    def silent_tools(self) -> list[Finding]:
        found = []
        for tool in self.session.scalars(select(Integration).where(Integration.operation_id == self.operation_id)):
            if tool.status is IntegrationStatus.DISABLED:
                continue
            if tool.status is not IntegrationStatus.OFFLINE:
                online = tool.status is IntegrationStatus.ONLINE
                verdict = Verdict.WELL if online else Verdict.UNDECIDED
                said = {} if online else {"undecided": "It is being checked again."}
                found.append(Finding(AlertKind.TOOL_SILENT, "integration", tool.id, verdict, detail=dict(said)))
                continue
            affected = self._reported_by(tool)
            summary = f"{tool.name} does not answer."
            if affected:
                which = "Its tunnel is" if affected == 1 else f"Its {affected} tunnels are"
                summary += f" {which} unknown for now, which does not mean disconnected."
            detail: dict[str, Any] = {
                "name": tool.name, "error": tool.last_error, "last_success_at": _iso(tool.last_success_at),
                "tunnels": affected,
            }  # fmt: skip
            found.append(Finding(AlertKind.TOOL_SILENT, "integration", tool.id, Verdict.TROUBLE, summary, detail))
        return found

    def _reported_by(self, tool: Integration) -> int:
        unknown = {tunnel.id for tunnel in self.tunnels if tunnel.state is TunnelState.UNKNOWN}
        reported = self.session.scalars(
            select(Observation.entity_id).where(
                Observation.operation_id == self.operation_id,
                Observation.entity_type == EntityType.TUNNEL,
                Observation.source_ref == str(tool.id),
                Observation.missing_since.is_(None),
            )
        )
        return len(unknown & set(reported))

    # -- conflicts --------------------------------------------------------------

    def conflicts(self) -> list[Finding]:
        differing: dict[tuple[EntityType, uuid.UUID], list[dict[str, Any]]] = defaultdict(list)
        for item in self.session.scalars(
            select(Observation)
            .where(Observation.operation_id == self.operation_id, cast(Observation.conflicts, Text) != "{}")
            .order_by(Observation.first_observed_at, Observation.id)
        ):
            for name, conflict in item.conflicts.items():
                if not conflict.get("dismissed"):
                    differing[(item.entity_type, item.entity_id)].append(
                        {
                            "field": name, "source": item.source_name, "observation_id": str(item.id),
                            "recorded": self._readable(name, conflict["recorded"]),
                            "reported": self._readable(name, conflict["reported"]),
                            "item": f"{item.id}/{name}/{conflict['reported']}",
                        }
                    )  # fmt: skip
        found = []
        for (type_, id_), fields in differing.items():
            entity: Any = self.session.get(MODELS[type_], id_)
            if entity is None or entity.review_status is ReviewStatus.REJECTED:
                continue
            name = self._name(entity)
            sources = ", ".join(dict.fromkeys(one["source"] for one in fields))
            detail = {
                "name": name,
                "items": [one.pop("item") for one in fields],
                "fields": fields,
                "host_id": str(entity.host_id) if hasattr(entity, "host_id") else None,
            }
            summary = f"What is recorded for the {type_.value} {name} differs from what {sources} reports."
            found.append(Finding(AlertKind.CONFLICT, type_.value, id_, Verdict.TROUBLE, summary, detail))
        raised = {finding.key for finding in found}
        for key, alert in self.known.items():
            if alert.kind != AlertKind.CONFLICT.value or alert.status != AlertStatus.ACTIVE.value or key in raised:
                continue
            entity = self.session.get(MODELS[EntityType(alert.subject_type)], alert.subject_id)
            if entity is not None and entity.review_status is not ReviewStatus.REJECTED:
                found.append(Finding(AlertKind.CONFLICT, alert.subject_type, alert.subject_id, Verdict.WELL))
        return found

    def _readable(self, field_name: str, value: Any) -> str:
        """Ids mean nothing to a person."""
        kind = {"network_id": EntityType.NETWORK, "tunnel_id": EntityType.TUNNEL, "source_host_id": EntityType.HOST,
                "target_host_id": EntityType.HOST}.get(field_name)  # fmt: skip
        if kind is not None and value is not None:
            entity = self.session.get(MODELS[kind], uuid.UUID(value))
            return self._name(entity) if entity is not None else "a record that is gone"
        return "nothing" if value is None else str(value)

    # -- stale records -------------------------------------------------------------

    def stale_records(self) -> list[Finding]:
        """Only of what the operator works with: tunnels, and the hosts that carry or matter.

        A target found once by a scan is out of date a day later, and that is
        neither surprising nor urgent.
        """
        found = []
        for tunnel in self.tunnels:
            if tunnel.state is TunnelState.DISCONNECTED:
                continue  # Known to be down, which says more.
            standing = standing_of_state(
                tunnel.state, tunnel.state_updated_at, tunnel.last_verified_at, tunnel.stale_since, self.now
            )
            old = tunnel.stale_since is not None or (tunnel.state in _UP and standing.stale)
            if not old:
                found.append(Finding(AlertKind.STALE, "tunnel", tunnel.id, Verdict.WELL))
                continue
            name = self._name(tunnel)
            summary = f"The tunnel {name} is recorded as {tunnel.state.value}, but nothing has confirmed that lately."
            if tunnel.state is TunnelState.UNKNOWN:
                summary = f"The tunnel {name} has not been seen for a while."
            found.append(
                Finding(
                    AlertKind.STALE, "tunnel", tunnel.id, Verdict.TROUBLE, summary,
                    {"name": name, "seen_at": _iso(standing.as_of)},
                )
            )  # fmt: skip

        relevant = self._relevant_hosts()
        # Nothing hears from the far end of a tunnel that is down. The tunnel is what to look at.
        cut_off = {tunnel.target_host_id for tunnel in self.tunnels if tunnel.state is TunnelState.DISCONNECTED}
        old_parts: dict[uuid.UUID, list[tuple[EntityType, Any]]] = defaultdict(list)
        for type_, model in ((EntityType.INTERFACE, NetworkInterface), (EntityType.ROUTE, RoutingEntry)):
            items: Any = self.session.scalars(
                select(model).where(model.host_id.in_(relevant), model.review_status != ReviewStatus.REJECTED)
            )
            for item in items:
                if item.is_stale:
                    old_parts[item.host_id].append((type_, item))
        for id_ in relevant:
            host = self.hosts[id_]
            parts = old_parts.get(id_, [])
            if (parts or host.is_stale) and id_ in cut_off:
                why = "The tunnel to it is disconnected, so nothing can report it."
                found.append(Finding(AlertKind.STALE, "host", id_, Verdict.UNDECIDED, detail={"undecided": why}))
                continue
            if not parts and not host.is_stale:
                found.append(Finding(AlertKind.STALE, "host", id_, Verdict.WELL))
                continue
            kinds = [type_ for type_, _ in parts]
            what = [
                _count(kinds.count(type_), type_.value) for type_ in (EntityType.INTERFACE, EntityType.ROUTE) if type_ in kinds
            ]
            name = self._name(host)
            subject = f"{' and '.join(what)} of {name}" if what else name
            has = "has" if len(parts) <= 1 else "have"
            seen = [item.last_observed_at for _, item in parts] or [host.last_observed_at]
            detail: dict[str, Any] = {
                "name": name,
                "items": [f"{type_.value}:{item.id}" for type_, item in parts] or [f"host:{id_}"],
                "records": [self._name(item) for _, item in parts][:10],
                "seen_at": _iso(min((at for at in seen if at), default=None)),
            }
            found.append(
                Finding(AlertKind.STALE, "host", id_, Verdict.TROUBLE, f"{subject} {has} not been seen for a while.", detail)
            )
        return found

    def _relevant_hosts(self) -> list[uuid.UUID]:
        ends = {id_ for tunnel in self.tunnels for id_ in (tunnel.source_host_id, tunnel.target_host_id)}
        ends |= set(self.session.scalars(select(Integration.host_id).where(Integration.operation_id == self.operation_id)))
        carrying = (HostRole.OPERATOR, HostRole.PIVOT)
        return [h.id for h in self.hosts.values() if h.is_important or h.id in ends or h.primary_role in carrying]

    # -- routes to important hosts ----------------------------------------------------

    def unreachable_hosts(self) -> list[Finding]:
        important = [host for host in self.hosts.values() if host.is_important]
        if not important:
            return []
        operators = [host for host in self.hosts.values() if host.primary_role is HostRole.OPERATOR]
        if not operators:
            why = "No host has the operator role, so there is nowhere to look from."
            return [
                Finding(AlertKind.HOST_UNREACHABLE, "host", host.id, Verdict.UNDECIDED, detail={"undecided": why})
                for host in important
            ]
        engine = Engine.of(self.session, self.operation_id)
        best: dict[str, tuple[int, str, list[str]]] = {}
        for operator in operators:
            for item in engine.reach(f"host:{operator.id}").hosts:
                way = (_RANK.index(item.outcome), item.outcome, item.tunnel_ids)
                if item.id not in best or way[0] > best[item.id][0]:
                    best[item.id] = way
        names = {str(tunnel.id): self._name(tunnel) for tunnel in self.tunnels}
        return [
            self._route_to(engine, operators, host, *best[str(host.id)][1:], names)
            for host in important
            if host.primary_role is not HostRole.OPERATOR and str(host.id) in best
        ]

    def _route_to(
        self, engine: Engine, operators: list[Host], host: Host, outcome: str, tunnels: list[str], names: dict[str, str]
    ) -> Finding:
        def finding(verdict: Verdict, summary: str = "", **detail: Any) -> Finding:
            return Finding(AlertKind.HOST_UNREACHABLE, "host", host.id, verdict, summary, detail)

        alert = self.known.get((AlertKind.HOST_UNREACHABLE.value, "host", host.id))
        last: Optional[dict[str, Any]] = alert.detail.get("last_route") if alert else None
        before = _RANK.index(last["outcome"]) if last else 0
        now = _RANK.index(outcome)
        if outcome == "reachable" or (outcome in _SOME_WAY and now >= before) or (outcome == "port_only" and now == before):
            route = {"outcome": outcome, "at": _iso(self.now), "tunnels": [names[id_] for id_ in tunnels if id_ in names]}
            well = finding(Verdict.WELL)
            # The time is of no use unless something else changed too.
            same = last is not None and {**last, "at": None} == {**route, "at": None}
            well.remember = {"last_route": last if same else route}
            return well
        if outcome in _SOME_WAY:
            return finding(Verdict.UNDECIDED, undecided="A route is recorded again, but whether it works is not certain.")
        name, start = self._name(host), operators[0]
        reasons = engine.trace(f"host:{start.id}", f"host:{host.id}", count=1).interpretations
        why = [reason.message for found in reasons for reason in found.reasons][:3]
        summary = f"No route leads to {name} any more." if last else f"No route to {name} is recorded."
        if outcome == "port_only":
            summary = f"Only a forwarded port of {name} can still be reached." if last else f"Only a forwarded port of {name} can be reached."
        return finding(
            Verdict.TROUBLE, summary, name=name, had_route=last is not None, last_route=last, reasons=why,
            source=f"host:{start.id}", source_name=self._name(start),
        )  # fmt: skip


#: Worst first.
_RANK = ["unreachable", "port_only", "uncertain", "partial", "reachable"]
_SOME_WAY = ("uncertain", "partial")


def _iso(value: Optional[datetime]) -> Optional[str]:
    return value.isoformat() if value else None
