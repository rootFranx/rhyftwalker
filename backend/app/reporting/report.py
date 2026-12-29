"""The engagement report: one page that needs nothing else.

Every statement carries how it is known. Conclusions about routes are always
marked as inferred, however good the records under them are, because
RHYFTWALKER never sends anything to test one.
"""
import enum
import uuid
from collections import Counter
from collections.abc import Callable, Iterable
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from sqlalchemy.orm import Session

from app import __version__
from app.alerts.attention import attention
from app.graph.dependency_graph import build_dependency_graph
from app.intelligence.dependency_engine import dependency_impact
from app.models.alert import AlertKind
from app.models.discovery import JobKind, JobStatus
from app.models.host import HostRole
from app.models.integration import IntegrationKind
from app.models.operation import Operation, OperationStatus
from app.models.provenance import ReviewStatus
from app.models.tunnel import Tunnel, TunnelState
from app.reporting import drawing
from app.reporting.export import left_out_names
from app.reporting.leave_out import LeaveOut, without_macs
from app.reporting.markup import Html, bullets, join, table, tag
from app.reporting.records import Records, ports, read, tunnel_kind
from app.reporting.timeline import timeline
from app.routing.engine import Engine
from app.routing.policy import Basis, Freshness, Standing, standing_of_state
from app.schemas.alert import AttentionItem
from app.schemas.route import ExplainedRoute, Interpretation
from app.services.engagement import report as scope_report

#: Hosts routes are worked out from, and destinations for each of them.
STARTS, DESTINATIONS = 3, 12
#: Rows of one table. The export has all of them.
ROWS = 400
_STYLE = (Path(__file__).parent / "report.css").read_text(encoding="utf-8")


class Known(str, enum.Enum):
    """The four ways a statement in the report can be known."""

    OBSERVED = "observed"
    BY_HAND = "entered by hand"
    INFERRED = "inferred"
    UNVERIFIED = "not verified"


_MEANING = {
    Known.OBSERVED: "A scan, a collection or a connected tool reported it. The date is when it last did.",
    Known.BY_HAND: "An operator recorded it. No tool has reported it, and the date is when it was recorded.",
    Known.INFERRED: "Worked out from other records. Every route and every consequence of a failure is of this kind. Nothing was sent to test it.",
    Known.UNVERIFIED: "Recorded, but nothing says whether it is so at present.",
}
_OF_BASIS = {
    Basis.VERIFIED: Known.OBSERVED, Basis.REPORTED: Known.OBSERVED, Basis.CONFIGURED: Known.BY_HAND,
    Basis.INFERRED: Known.INFERRED, Basis.UNKNOWN: Known.UNVERIFIED,
}  # fmt: skip
_OUTCOME = {
    "reachable": "Route recorded", "uncertain": "Uncertain", "partial": "Part of it only",
    "port_only": "Single port only", "unreachable": "No route",
}  # fmt: skip


def mark(known: Known, note: str = "") -> Html:
    shape = {Known.OBSERVED: "●", Known.BY_HAND: "■", Known.INFERRED: "◇", Known.UNVERIFIED: "○"}[known]
    return tag("span", tag("span", shape, aria_hidden="true"), f" {known.value}{', ' + note if note else ''}", class_=f"mark {known.name.lower().replace('_', '-')}")


def when(value: Optional[datetime]) -> Html:
    if value is None:
        return tag("span", "never", class_="quiet")
    return tag("time", value.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M"), class_="mono", datetime=value.isoformat())


def count(number: int, one: str, many: Optional[str] = None) -> str:
    return f"{number:,} {one if number == 1 else many or one + 's'}"


def listed(names: Iterable[str], limit: int = 12) -> str:
    names = list(names)
    return ", ".join(names[:limit]) + (f" and {len(names) - limit} more" if len(names) > limit else "")


def quiet(text: Any) -> Html:
    return tag("span", text, class_="quiet")


def mono(text: Any) -> Html:
    return tag("span", text, class_="mono")


def _known_record(record: Any) -> Html:
    """For anything a source can report."""
    if record.last_observed_at is None:
        return join([mark(Known.BY_HAND), " ", when(record.created_at)])
    notes = [*(["not reviewed"] if record.review_status is ReviewStatus.DISCOVERED else []), *(["stale"] if record.is_stale else [])]
    return join([mark(Known.OBSERVED, ", ".join(notes)), " ", when(record.last_observed_at)])


def _known_standing(standing: Any) -> Html:
    age = {Freshness.STALE: "out of date", Freshness.AGEING: "getting old"}.get(standing.freshness, "")
    return join([mark(_OF_BASIS[standing.basis], age), *([" ", when(standing.as_of)] if standing.as_of else [])])


def _state(tunnel: Tunnel, now: datetime) -> Standing:
    return standing_of_state(tunnel.state, tunnel.state_updated_at, tunnel.last_verified_at, tunnel.stale_since, now)


class Report:
    def __init__(self, session: Session, operation: Operation, leave: frozenset[LeaveOut], now: Optional[datetime] = None) -> None:
        self.session, self.operation, self.leave = session, operation, leave
        self.now = now or datetime.now(timezone.utc)
        self.r: Records = read(session, operation)
        self.engine = Engine.of(session, operation.id)
        self.engine.now = self.now
        self.addresses = {id_: [i.ip_address for i in items] for id_, items in self.r.interfaces_of().items()}
        self.numbers = drawing.tunnel_numbers(self.r)
        self.scope = scope_report(session, operation)
        operators = [h for h in self.r.hosts.values() if h.primary_role is HostRole.OPERATOR]
        self.starts, self.more_starts = operators[:STARTS], max(0, len(operators) - STARTS)
        self.reach = {h.id: self.engine.reach(f"host:{h.id}") for h in self.starts}
        targets = [str(id_) for id_ in self.r.hosts]
        self.weak = {h.id: self.engine.weak_points(str(h.id), [t for t in targets if t != str(h.id)]) for h in self.starts}
        self.issues = self._issues()
        self.conflicts = [
            (item, field, conflict)
            for item in self.r.observations for field, conflict in item.conflicts.items()
            if not conflict.get("dismissed")
        ]  # fmt: skip

    def _issues(self) -> list[AttentionItem]:
        # Conflicts have a table of their own, which also has those no alert was raised for yet.
        found = [item for item in attention(self.session, self.operation) if item.kind != AlertKind.CONFLICT.value]
        for item in found:
            if item.kind == AlertKind.TOOL_SILENT.value:
                item.context = []  # Repeats where the tool is.
        return found

    # -- the page -------------------------------------------------------------

    def html(self) -> str:
        sections: list[tuple[str, str, Callable[[], list[Any]]]] = [
            ("scope", "Engagement and scope", self._scope),
            ("summary", "Executive summary", self._summary),
            ("topology", "Network topology", self._topology),
            ("infrastructure", "Infrastructure", self._infrastructure),
            ("routes", "Important routes and their evidence", self._routes),
            ("failure", "Dependencies and single points of failure", self._failure),
            ("findings", "Findings and unresolved issues", self._findings),
            ("timeline", "Timeline", self._timeline),
            ("limits", "Freshness and limits of verification", self._limits),
        ]
        body = [
            tag("section", tag("h2", tag("span", f"{n}", class_="number-of"), title), *write(), id=id_)
            for n, (id_, title, write) in enumerate(sections, 1)
        ]
        contents = tag("nav", tag("ol", *(tag("li", tag("a", title, href=f"#{id_}")) for id_, title, _ in sections)), aria_label="Contents")
        page = tag("main", self._head(), contents, self._how_to_read(), *body, self._foot())
        text = (
            '<!doctype html>\n<html lang="en"><head><meta charset="utf-8">'
            # Whatever a record says, the page cannot run or fetch anything.
            "<meta http-equiv=\"Content-Security-Policy\" content=\"default-src 'none'; style-src 'unsafe-inline'\">"
            '<meta name="viewport" content="width=device-width, initial-scale=1">'
            f"{tag('title', f'{self.operation.name}: engagement report')}<style>{_STYLE}</style></head><body>{page}</body></html>\n"
        )
        return without_macs(text) if LeaveOut.MAC in self.leave else text

    def _head(self) -> Html:
        op = self.operation
        facts = [("Prepared", join([when(self.now), " UTC"])), ("State of the records", f"up to event {self.r.latest_event}")]
        if LeaveOut.CLIENT not in self.leave:
            facts = [("Client", op.client or "not recorded"), ("Reference", op.reference or "not recorded"), *facts]
        if op.status is OperationStatus.ARCHIVED:
            facts.append(("Operation", "archived"))
        left = left_out_names(self.leave)
        return tag(
            "header", tag("p", "Engagement report", class_="kind"), tag("h1", op.name),
            tag("dl", *(tag("div", tag("dt", name), tag("dd", value)) for name, value in facts), class_="facts"),
            *([tag("p", tag("strong", "Left out on request: "), f"{', '.join(left)}.", class_="notice")] if left else []),
        )  # fmt: skip

    def _how_to_read(self) -> Html:
        rows = [tag("div", tag("dt", mark(known)), tag("dd", text)) for known, text in _MEANING.items()]
        return tag("aside", tag("h2", "How each statement is known"), tag("dl", *rows), tag("p", "Times are in UTC."), class_="reading")

    def _foot(self) -> Html:
        return tag("footer", f"Made by RHYFTWALKER {__version__} from the records of the operation {self.operation.id}.")

    # -- sections ---------------------------------------------------------------

    def _scope(self) -> list[Any]:
        op = self.operation
        facts: list[tuple[str, Any]] = [
            ("Dates", f"{op.starts_on or 'not recorded'} to {op.ends_on or 'not recorded'}" if op.starts_on or op.ends_on else "not recorded"),
            ("Included", mono(", ".join(op.included_ranges)) if op.included_ranges else "no ranges recorded"),
            ("Excluded", mono(", ".join(op.excluded_ranges)) if op.excluded_ranges else "none"),
        ]
        if self.r.scan_ranges:
            facts.append(("Authorised for scanning", mono(", ".join(s.cidr for s in self.r.scan_ranges if s.enabled)) or "none"))
        parts: list[Any] = [tag("dl", *(tag("div", tag("dt", name), tag("dd", value)) for name, value in facts), class_="facts wide")]
        if LeaveOut.CLIENT not in self.leave:
            for title, text in (("Description", op.description), ("Rules of engagement", op.rules_of_engagement), ("Engagement notes", op.notes)):
                if text:
                    parts += [tag("h3", title), tag("p", text, class_="written")]
        rows = [
            [kind, name, standing.replace("_", " ")]
            for kind, items, name_of in (("Host", self.scope.hosts, self.r.host_name), ("Network", self.scope.networks, self.r.network_name))
            for item in items for name, standing in [(name_of(item.id), item.standing.value)]
        ]  # fmt: skip
        if not op.included_ranges:
            parts.append(tag("p", "No included ranges are recorded, so records cannot be compared with a scope beyond the excluded ranges."))
        if rows:
            parts += [
                tag("h3", "Records that are not simply inside the scope"),
                tag("p", "Being listed here means that something was recorded, not that it was contacted."), self._table(["Kind", "Name", "Standing"], rows),
            ]  # fmt: skip
        elif op.included_ranges:
            parts.append(tag("p", "Every recorded host with an address and every network is inside the included ranges."))
        return parts

    def _summary(self) -> list[Any]:
        r, states = self.r, Counter(t.state for t in self.r.tunnels.values())
        parts: list[Any] = [
            tag(
                "div", *(
                    tag("div", tag("strong", f"{number:,}"), tag("span", name))
                    for number, name in (
                        (len(r.hosts), "hosts"), (len(r.networks), "networks"), (len(r.tunnels), "tunnels"),
                        (states[TunnelState.CONNECTED], "tunnels recorded as connected"), (len(self.issues) + len(self.conflicts), "open issues"),
                    )
                ), class_="figures",
            )
        ]  # fmt: skip
        points: list[Any] = []
        if not self._all_records():
            return [*parts, tag("p", "Nothing is recorded yet.")]
        if not self.starts:
            points.append("No host has the operator role, so reach and single points of failure could not be worked out.")
        for start in self.starts:
            others = [i for i in self.reach[start.id].hosts if i.id != str(start.id)]
            by = Counter(str(i.outcome) for i in others)
            if not others:
                continue
            rest = [f"{by[key]:,} {text}" for key, text in (("uncertain", "by a route that may not hold"), ("port_only", "on single ports only"), ("unreachable", "not at all")) if by[key]]
            points.append(
                join([f"From {self.r.host_name(start.id)}, the records give a complete route to {by['reachable']:,} of {count(len(others), 'other host')}", f" ({', '.join(rest)})" if rest else "", ". ", mark(Known.INFERRED)])
            )
            weak = self.weak[start.id]
            worst = [
                *((len(i.affected_destination_host_ids), self.r.host_name(uuid.UUID(i.host_id))) for i in weak.single_point_of_failure_hosts),
                *((len(i.affected_destination_host_ids), f"the tunnel {self._tunnel(uuid.UUID(i.tunnel_id))}") for i in weak.single_point_of_failure_tunnels),
            ]
            if worst:
                lost, name = max(worst, key=lambda item: item[0])
                points.append(join([f"{count(len(worst), 'single failure')} would cut off part of that. The worst is the loss of {name}, which costs {count(lost, 'host')}. ", mark(Known.INFERRED)]))
        lost_tunnels = [self._tunnel(t.id) for t in r.tunnels.values() if t.state is TunnelState.DISCONNECTED]
        if lost_tunnels:
            points.append(f"{count(len(lost_tunnels), 'tunnel is', 'tunnels are')} recorded as disconnected: {listed(lost_tunnels, 5)}.")
        unknown = states[TunnelState.UNKNOWN]
        if unknown:
            points.append(join([f"The state of {count(unknown, 'tunnel is', 'tunnels is')} not known. ", mark(Known.UNVERIFIED)]))
        critical = sum(1 for item in self.issues if item.severity == "critical")
        if critical:
            points.append(f"{count(critical, 'issue is', 'issues are')} critical. See Findings and unresolved issues.")
        waiting = sum(1 for item in self._all_records() if item.review_status is ReviewStatus.DISCOVERED)
        by_hand = sum(1 for item in self._all_records() if item.last_observed_at is None)
        total = len(self._all_records())
        points.append(f"Of {count(total, 'record')}, {by_hand:,} rest only on what an operator entered, and {waiting:,} were reported by a source and not reviewed yet.")
        return [*parts, bullets(points, "points")]

    def _topology(self) -> list[Any]:
        if not self.r.hosts and not self.r.networks:
            return [tag("p", "No infrastructure is recorded.")]
        picture = drawing.draw(self.r, [h.id for h in self.starts])
        notes = ["Networks are boxes, ordered by how many steps they are from the operator. Numbers refer to the table of tunnels. The drawing shows the last recorded states, not live traffic."]
        if picture.hosts_hidden:
            notes.append(f"{count(picture.hosts_hidden, 'host')} without a tunnel {'is' if picture.hosts_hidden == 1 else 'are'} only counted in the drawing.")
        if picture.networks_hidden:
            notes.append(f"{count(picture.networks_hidden, 'network')} without a tunnel {'is' if picture.networks_hidden == 1 else 'are'} not drawn.")
        return [tag("figure", picture.svg, drawing.legend(), tag("figcaption", " ".join(notes)), class_="picture")]

    def _infrastructure(self) -> list[Any]:
        r = self.r
        opened: dict[uuid.UUID, list[Html]] = {}
        for found in ports(r) if LeaveOut.EVIDENCE not in self.leave else ():
            text = ", ".join(map(str, found.open)) or "none open"
            gone = ", no answer since" if found.observation.missing_since else ""
            opened.setdefault(found.host_id, []).append(
                tag("div", mono(text), " ", quiet(join([f"{found.observation.source_name}, ", when(found.observation.last_observed_at), gone])))
            )
        show_ports = LeaveOut.EVIDENCE not in self.leave
        hosts = [
            [
                join([tag("strong", r.host_name(h.id)), *([" ", tag("span", "important", class_="flag")] if h.is_important else [])]),
                h.primary_role.value if h.primary_role is not HostRole.UNKNOWN else quiet("not known"),
                mono(", ".join(self.addresses.get(h.id, []))) if self.addresses.get(h.id) else quiet("none"),
                *([join(opened.get(h.id, [quiet("not scanned")]))] if show_ports else []), _known_record(h),
            ]
            for h in r.hosts.values()
        ]  # fmt: skip
        members = Counter(network for network, _ in {(i.network_id, i.host_id) for i in r.interfaces.values()})
        networks = [
            [mono(n.cidr), n.label or quiet("no label"), "authorised target" if n.is_target_scope else quiet("not marked"), f"{members[n.id]:,}", _known_record(n)]
            for n in r.networks.values()
        ]  # fmt: skip
        macs = LeaveOut.MAC not in self.leave
        interfaces = [
            [r.host_name(i.host_id), mono(i.ip_address), i.interface_name or quiet("not recorded"), *([mono(i.mac_address) if i.mac_address else quiet("not recorded")] if macs else []), r.network_name(i.network_id) or quiet("not placed"), _known_record(i)]
            for i in r.interfaces.values()
        ]  # fmt: skip
        tunnels = [
            [
                self.numbers[t.id], r.tunnel_name(t.id), mono(tunnel_kind(t) + (f" to {t.forwards_to}" if t.forwards_to else "")),
                tag("span", t.state.value, class_=f"state {t.state.value}"), _known_standing(_state(t, self.now)), _known_record(t),
            ]
            for t in r.tunnels.values()
        ]  # fmt: skip
        routes = [
            [
                r.host_name(e.host_id), mono(e.destination),
                mono(e.gateway) if e.gateway else (r.tunnel_name(e.tunnel_id) if e.tunnel_id in r.tunnels else quiet("direct")),
                e.interface_name or quiet("not recorded"), _known_record(e),
            ]
            for e in r.routes.values()
        ]  # fmt: skip
        parts: list[Any] = [
            tag("h3", "Hosts"), self._table(["Host", "Role", "Addresses", *(["Open ports"] if show_ports else []), "Known"], hosts),
            tag("h3", "Networks"), self._table(["Range", "Label", "Scope", "Hosts", "Known"], networks),
            tag("h3", "Interfaces"), self._table(["Host", "Address", "Name", *(["MAC"] if macs else []), "Network", "Known"], interfaces),
            tag("h3", "Tunnels"), self._table(["No.", "Tunnel", "Kind", "State", "State known", "Record known"], tunnels),
        ]  # fmt: skip
        if routes:
            parts += [
                tag("h3", "Routing tables"),
                tag("p", "Where each host is configured to send traffic. An entry does not show that anything answers."),
                self._table(["On host", "Destination", "Goes to", "Interface", "Known"], routes),
            ]  # fmt: skip
        if LeaveOut.NOTES not in self.leave and r.notes:
            parts += [tag("h3", "Operator notes"), tag("p", "Written by operators about records. They are opinions and reminders, not evidence."), *(self._note(n) for n in r.notes[:ROWS])]
        return parts

    def _note(self, note: Any) -> Html:
        by = "" if LeaveOut.PEOPLE in self.leave else f"{note.author or 'unknown'}, "
        about = join([f"{note.entity_type.capitalize()} ", tag("strong", self.r.name_of(note.entity_type, note.entity_id)), " ", quiet(join([by, when(note.edited_at or note.created_at)]))])
        return tag("div", tag("p", about), tag("p", note.body, class_="written"), class_="note")

    def _destinations(self) -> tuple[list[tuple[str, str]], str, int]:
        """What a route is worth explaining to, why those, and how many more there are."""
        r = self.r
        important = [h for h in r.hosts.values() if h.is_important]
        if important:
            found = [(f"host:{h.id}", r.host_name(h.id)) for h in important]
            why = "To every host marked as important."
        else:
            wanted = [n for n in r.networks.values() if n.is_target_scope]
            found = [(f"network:{n.id}", r.network_name(n.id)) for n in wanted or r.networks.values()]
            why = "No host is marked as important, so these are the routes to " + ("each network marked as a target." if wanted else "each network.")
        return found[:DESTINATIONS], why, max(0, len(found) - DESTINATIONS)

    def _routes(self) -> list[Any]:
        if not self.starts:
            return [tag("p", "Routes start at a host with the operator role, and none is recorded.")]
        places, why, more = self._destinations()
        parts: list[Any] = [
            tag("p", why, " Each route follows recorded networks, routing tables and tunnels, only as far as each can carry. ", mark(Known.INFERRED)),
        ]
        if more:
            parts.append(tag("p", f"{count(more, 'further destination')} {'is' if more == 1 else 'are'} not listed."))
        if self.more_starts:
            parts.append(tag("p", f"{count(self.more_starts, 'further operator host')} {'is' if self.more_starts == 1 else 'are'} not listed as a start."))
        for start in self.starts:
            for place, name in places:
                if place == f"host:{start.id}":
                    continue
                for found in self.engine.trace(f"host:{start.id}", place, count=3).interpretations:
                    parts.append(self._route(self.r.host_name(start.id), name, found))
        return parts

    def _route(self, start: str, name: str, found: Interpretation) -> Html:
        parts: list[Any] = [
            tag("h3", f"{start} to {name}"),
            tag("p", tag("span", _OUTCOME[found.outcome], class_=f"outcome {found.outcome}"), " ", found.summary),
        ]
        if found.reasons:
            parts.append(bullets(join([reason.message, *([" ", quiet(reason.remedy)] if reason.remedy else [])]) for reason in found.reasons))
        if found.routes:
            best = found.routes[0]
            if best.steps:
                parts.append(tag("p", f"{best.carries}. Weakest evidence: ", _known_standing(best)))
                parts.append(self._steps(best))
            if len(found.routes) > 1:
                more = [" → ".join([route.steps[0].origin.name, *(step.to.name for step in route.steps)]) for route in found.routes[1:] if route.steps]
                parts.append(tag("p", tag("strong", "Other routes: "), "; ".join(more), "."))
        return tag("article", *parts, class_="route")

    def _steps(self, route: ExplainedRoute) -> Html:
        rows = []
        for number, step in enumerate(route.steps, 1):
            said = [("Doubt", step.doubts), ("Limit", step.restrictions), ("Assumption", step.assumptions)]
            what = [tag("div", step.summary), *(tag("div", tag("strong", f"{title}: "), text, class_="aside") for title, items in said for text in items)]
            evidence = [tag("div", item.label, " ", _known_standing(item), quiet(f" source: {item.source}")) for item in step.evidence]
            rows.append([number, join(what), join(evidence) if evidence else quiet("No record supports this step.")])
        return table(["", "Step", "Evidence"], rows, "steps")

    def _failure(self) -> list[Any]:
        r, parts = self.r, []
        parts.append(tag("h3", "Recorded dependencies"))
        if r.dependencies:
            graph = build_dependency_graph(self.session, self.operation.id)
            parts.append(tag("p", "Entered by an operator: one tunnel runs through, or relies on, another. ", mark(Known.BY_HAND)))
            parts.append(self._table(["Tunnel", "Relies on", "For"], [[self._tunnel(d.dependent_tunnel_id), self._tunnel(d.depends_on_tunnel_id), d.dependency_type.value.replace("_", " ")] for d in r.dependencies]))
            falls = [(id_, [uuid.UUID(x) for x in dependency_impact(graph, str(id_))]) for id_ in r.tunnels]
            rows = [[self._tunnel(id_), len(lost), listed(sorted(self._tunnel(x) for x in lost if x in r.tunnels))] for id_, lost in sorted(falls, key=lambda f: -len(f[1])) if lost]
            parts += [tag("p", "If one fails, these go down with it, directly or in turn. ", mark(Known.INFERRED)), self._table(["If this fails", "Tunnels lost", "Which"], rows)]
        else:
            parts.append(tag("p", "None recorded. That does not show that the tunnels are independent of each other."))
        parts.append(tag("h3", "Single points of failure"))
        if not self.starts:
            parts.append(tag("p", "Not worked out, because no host has the operator role."))
        for start in self.starts:
            weak = self.weak[start.id]
            losses: list[tuple[str, str, list[str]]] = [("Host", r.host_name(uuid.UUID(i.host_id)), i.affected_destination_host_ids) for i in weak.single_point_of_failure_hosts]
            losses += [("Tunnel", self._tunnel(uuid.UUID(i.tunnel_id)), i.affected_destination_host_ids) for i in weak.single_point_of_failure_tunnels]
            losses.sort(key=lambda row: -len(row[2]))
            shown = [[kind, name, len(lost), listed(sorted(r.host_name(uuid.UUID(id_)) for id_ in lost))] for kind, name, lost in losses]
            parts.append(tag("p", f"Losing one of these cuts {r.host_name(start.id)} off from hosts it has a route to. " if losses else f"No single failure cuts {r.host_name(start.id)} off from a host it has a route to. ", mark(Known.INFERRED)))
            if losses:
                parts.append(self._table(["Kind", "If this fails", "Hosts lost", "Which"], shown))
        return parts

    def _findings(self) -> list[Any]:
        parts: list[Any] = []
        rows = [
            [
                tag("span", item.severity, class_=f"severity {item.severity}"), join([tag("strong", item.title), *(tag("div", text, class_="aside") for text in item.context)]),
                when(item.since) if item.since else quiet("not dated"), "acknowledged" if item.alert and item.alert.acknowledged_at else "open",
            ]
            for item in self.issues
        ]  # fmt: skip
        parts.append(self._table(["Weight", "Issue", "Since", ""], rows) if rows else tag("p", "No open alert, failed scan or scope problem is recorded."))
        parts.append(tag("h3", "Sources that disagree with the record"))
        if LeaveOut.EVIDENCE in self.leave:
            parts.append(tag("p", f"{count(len(self.conflicts), 'disagreement')} not settled. The values were left out on request."))
        elif self.conflicts:
            shown = [
                [self.r.name_of(o.entity_type.value, o.entity_id), field.removesuffix("_id").replace("_", " "), self._value(field, c.get("recorded")), self._value(field, c.get("reported")), join([o.source_name, " ", when(o.last_observed_at)])]
                for o, field, c in self.conflicts
            ]
            parts += [tag("p", "Neither value was chosen yet. The recorded one is used everywhere in this report."), self._table(["Record", "Field", "Recorded", "Reported", "By"], shown)]
        else:
            parts.append(tag("p", "None."))
        waiting = [item for item in self._all_records() if item.review_status is ReviewStatus.DISCOVERED]
        parts.append(tag("h3", "Waiting for review"))
        parts.append(tag("p", f"{count(len(waiting), 'record')} reported by a source {'has' if len(waiting) == 1 else 'have'} been neither accepted nor rejected by an operator." if waiting else "None."))
        return parts

    def _value(self, field: str, value: Any) -> Any:
        if value is None or value == "":
            return quiet("nothing")
        try:
            if field.endswith("host_id"):
                return self.r.host_name(uuid.UUID(str(value)))
            if field == "network_id":
                return self.r.network_name(uuid.UUID(str(value))) or quiet("a rejected network")
            if field == "tunnel_id":
                return self.r.tunnel_name(uuid.UUID(str(value)))
        except ValueError:
            pass
        return mono(value)

    def _timeline(self) -> list[Any]:
        if LeaveOut.EVENTS in self.leave:
            return [tag("p", "Left out on request.")]
        entries, earlier = timeline(self.session, self.r, self.leave)
        people = LeaveOut.PEOPLE not in self.leave
        rows = [[when(entry.at), entry.text, *([quiet(entry.by)] if people else [])] for entry in entries]
        parts: list[Any] = [tag("p", "What changed the infrastructure or needed attention. Repeated reports of the same state are left out, and single records are counted by day.")]
        if earlier:
            parts.append(tag("p", f"{count(earlier, 'earlier entry', 'earlier entries')} not shown. The JSON export has the whole log."))
        return [*parts, self._table(["Time", "Event", *(["By"] if people else [])], rows)]

    def _limits(self) -> list[Any]:
        r = self.r
        rows = []
        for name, items in (("Hosts", r.hosts), ("Networks", r.networks), ("Interfaces", r.interfaces), ("Tunnels", r.tunnels), ("Routing table entries", r.routes)):
            values: list[Any] = list(items.values())
            seen = [v.last_observed_at for v in values if v.last_observed_at]
            rows.append([name, len(values), sum(1 for v in values if v.last_observed_at is None), len(seen), sum(1 for v in values if v.is_stale), when(min(seen)) if seen else quiet("none"), when(max(seen)) if seen else quiet("none")])
        by_basis = Counter(_OF_BASIS[_state(t, self.now).basis] for t in r.tunnels.values())
        limits = [
            "Routes, reach and single points of failure are worked out from the records alone. RHYFTWALKER sends nothing to test a route, so a complete route means that the records support it, not that it was used.",
            "The absence of a record is not evidence of absence. A host, network or tunnel that nobody recorded or scanned for is not in this report.",
        ]
        if r.tunnels:
            limits.append(
                f"Of {count(len(r.tunnels), 'tunnel state')}, {by_basis[Known.OBSERVED]:,} came from the tool that carries the tunnel, {by_basis[Known.BY_HAND]:,} "
                f"from an operator, and {by_basis[Known.UNVERIFIED]:,} {'is' if by_basis[Known.UNVERIFIED] == 1 else 'are'} not known. A tunnel can drop at any time after its state was reported."
            )
        scans = [job for job in r.scans if job.kind is JobKind.REMOTE and job.status in (JobStatus.COMPLETED, JobStatus.STOPPED)]
        if scans:
            tried = sorted({port for job in scans for port in (job.settings.get("ports") or (job.settings.get("options") or {}).get("ports") or [])})
            limits.append(
                f"Open ports come from {count(len(scans), 'scan')} that tried TCP connections{' to ports ' + listed(map(str, tried), 32) if tried else ''}. Other ports, and UDP, were not looked at. "
                "A host that answered none of them is not recorded, and a firewall may answer for a host."
            )
        else:
            limits.append("No network scan was completed, so nothing is known about open ports.")
        if any(tool.kind is IntegrationKind.CHISEL for tool in r.tools):
            limits.append("Chisel has no interface to ask for its tunnels. Their state is read from the log of its server, and is only as complete as that log.")
        stale = [r.host_name(h.id) for h in r.hosts.values() if h.is_stale]
        if stale:
            limits.append(f"No source has seen these hosts lately, so they may have changed or gone: {listed(stale)}.")
        if r.rejected:
            limits.append(f"{count(r.rejected, 'record')} that an operator rejected {'is' if r.rejected == 1 else 'are'} not included.")
        return [
            tag("p", "How old the evidence was when this report was made."),
            self._table(["Records", "Total", "Only by hand", "Observed", "Stale", "Oldest sighting", "Latest sighting"], rows), tag("h3", "Limits"), bullets(limits, "points"),
        ]  # fmt: skip

    # -- helpers ------------------------------------------------------------------

    def _all_records(self) -> list[Any]:
        r = self.r
        return [*r.hosts.values(), *r.networks.values(), *r.interfaces.values(), *r.tunnels.values(), *r.routes.values()]

    def _tunnel(self, id_: uuid.UUID) -> str:
        """The number tells parallel tunnels apart."""
        return f"{self.numbers[id_]} {self.r.tunnel_name(id_)}" if id_ in self.numbers else self.r.tunnel_name(id_)

    @staticmethod
    def _table(headers: list[str], rows: list[list[Any]]) -> Html:
        if not rows:
            return tag("p", "None recorded.")
        more = len(rows) - ROWS
        shown = table(headers, rows[:ROWS])
        return join([shown, tag("p", f"{more:,} more rows are in the CSV and JSON exports.")]) if more > 0 else shown
