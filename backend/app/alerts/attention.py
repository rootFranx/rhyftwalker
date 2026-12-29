"""What to look at first: every active alert, and a few things that are wrong
with the operation itself instead of with one record.

A host that was found and has no tunnel is not on this list. That is what a
target looks like.
"""
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from sqlalchemy import or_, select
from sqlalchemy.dialects.postgresql import distinct_on
from sqlalchemy.orm import Session

from app.discovery.engagement import ScopeStanding, Window
from app.graph.dependency_graph import build_dependency_graph
from app.ingest.reconcile import entity_name
from app.intelligence.dependency_engine import dependency_impact
from app.models.alert import Alert, AlertKind, AlertStatus
from app.models.discovery import DiscoveryJob, DiscoveryScope, JobKind, JobStatus
from app.models.host import Host, HostRole
from app.models.operation import Operation
from app.models.provenance import ReviewStatus
from app.models.tunnel import Tunnel
from app.schemas.action import Action
from app.schemas.alert import AlertRead, AttentionItem, Severity, Subject
from app.services.engagement import report

_SEVERITY: dict[str, Severity] = {
    AlertKind.TUNNEL_LOST.value: "critical",
    AlertKind.HOST_UNREACHABLE.value: "critical",
    AlertKind.TOOL_SILENT.value: "warning",
    AlertKind.CONFLICT.value: "warning",
    AlertKind.STALE.value: "notice",
}
_ORDER = ["critical", "warning", "notice"]
#: A failed scan nobody repeated is history after this long.
_FAILURE_MATTERS_FOR = timedelta(days=7)
_LONG_AGO = datetime.min.replace(tzinfo=timezone.utc)


def severity_of(alert: Alert) -> Severity:
    if alert.kind == AlertKind.HOST_UNREACHABLE.value and not alert.detail.get("had_route"):
        return "warning"  # Not lost: never recorded.
    return _SEVERITY[alert.kind]


def read_alert(alert: Alert) -> AlertRead:
    values = {name: getattr(alert, name) for name in AlertRead.model_fields if name != "severity"}
    return AlertRead(**values, severity=severity_of(alert))


def attention(session: Session, operation: Operation) -> list[AttentionItem]:
    alerts = session.scalars(
        select(Alert).where(Alert.operation_id == operation.id, Alert.status == AlertStatus.ACTIVE.value)
    ).all()
    needs = _Needs(session, operation.id) if any(a.kind == AlertKind.TUNNEL_LOST.value for a in alerts) else None
    found = [_of_alert(alert, needs) for alert in alerts]
    found += [*_failed_jobs(session, operation.id), *_engagement(session, operation), *_unwatched(session, operation.id)]
    # What nobody has acknowledged first, then by weight, then the latest.
    found.sort(key=lambda item: item.since or _LONG_AGO, reverse=True)
    return sorted(found, key=lambda i: (bool(i.alert and i.alert.acknowledged_at), _ORDER.index(i.severity)))


class _Needs:
    """Which tunnels stop working when another does, by the recorded dependencies."""

    def __init__(self, session: Session, operation_id: uuid.UUID) -> None:
        self.graph = build_dependency_graph(session, operation_id)
        tunnels = session.scalars(select(Tunnel).where(Tunnel.operation_id == operation_id))
        self.names = {str(tunnel.id): entity_name(session, tunnel) for tunnel in tunnels}

    def on(self, tunnel_id: str) -> list[str]:
        if tunnel_id not in self.graph:
            return []
        names = sorted(self.names[id_] for id_ in dependency_impact(self.graph, tunnel_id) if id_ in self.names)
        if not names:
            return []
        more = f" and {len(names) - 5} more" if len(names) > 5 else ""
        return [f"Recorded as needing it: {', '.join(names[:5])}{more}."]


def _of_alert(alert: Alert, needs: Optional[_Needs]) -> AttentionItem:
    detail, context = alert.detail, []
    actions: list[Action] = []
    id_ = str(alert.subject_id)
    if alert.kind == AlertKind.TUNNEL_LOST.value:
        context = needs.on(id_) if needs else []
        actions = [
            Action(label="Report its state", form="tunnel-state", values={"id": id_}),
            Action(label="Show the tunnel", page="tunnels", values={"sel": f"tunnel:{id_}"}),
        ]
    elif alert.kind == AlertKind.TOOL_SILENT.value:
        context = [detail["error"]] if detail.get("error") else []
        actions = [
            Action(label="Check the connection", form="integration-edit", values={"id": id_}),
            Action(label="Show the tool", page="discovery", values={"tab": "tools"}),
        ]
    elif alert.kind == AlertKind.CONFLICT.value:
        context = [
            f"{one['field'].removesuffix('_id').replace('_', ' ').capitalize()}: recorded as {one['recorded']}, "
            f"{one['source']} reports {one['reported']}."
            for one in detail.get("fields", [])
        ]
        # Parts of a host are looked into on the host.
        host = detail.get("host_id")
        actions = [Action(label="Compare and settle", page="hosts" if host else _PAGES[alert.subject_type],
                          values={"sel": f"host:{host}" if host else f"{alert.subject_type}:{id_}"})]  # fmt: skip
    elif alert.kind == AlertKind.STALE.value:
        context = [", ".join(detail["records"])] if detail.get("records") else []
        if alert.subject_type == "tunnel":
            actions = [Action(label="Report its state", form="tunnel-state", values={"id": id_})]
        else:
            actions = [Action(label="Show the records", page="hosts", values={"sel": f"host:{id_}"})]
    elif alert.kind == AlertKind.HOST_UNREACHABLE.value:
        context = list(detail.get("reasons", []))
        if (last := detail.get("last_route")) and last["tunnels"]:
            context.append(f"The last route went through {', then '.join(last['tunnels'])}.")
        actions = [
            Action(label="Look into the route", page="routes", values={"from": detail["source"], "to": f"host:{id_}"})
        ]
    if detail.get("undecided"):
        context.append(detail["undecided"])
    return AttentionItem(
        key=f"alert:{alert.id}", kind=alert.kind, severity=severity_of(alert), title=alert.summary, context=context,
        since=alert.raised_at, subject=Subject(type=alert.subject_type, id=alert.subject_id, name=detail.get("name") or ""),
        alert=read_alert(alert), actions=actions,
    )  # fmt: skip


#: Where a record of each kind is looked into.
_PAGES: dict[str, Any] = {"host": "hosts", "network": "hosts", "tunnel": "tunnels"}


def _item(
    kind: str, key: str, title: str, context: list[str], actions: list[Action], *,
    since: Optional[datetime] = None, severity: Severity = "warning", subject: Optional[Subject] = None,
) -> AttentionItem:  # fmt: skip
    return AttentionItem(
        key=f"{kind}:{key}", kind=kind, severity=severity, title=title, context=context, since=since, subject=subject,
        alert=None, actions=actions,
    )  # fmt: skip


def _failed_jobs(session: Session, operation_id: uuid.UUID) -> list[AttentionItem]:
    """The latest attempt at something, if it failed."""
    latest = session.scalars(
        select(DiscoveryJob)
        .where(DiscoveryJob.operation_id == operation_id, DiscoveryJob.kind != JobKind.IMPORT)
        .where(or_(DiscoveryJob.kind == JobKind.LOCAL, DiscoveryJob.scope_id.is_not(None)))
        .ext(distinct_on(DiscoveryJob.kind, DiscoveryJob.scope_id))
        .order_by(DiscoveryJob.kind, DiscoveryJob.scope_id, DiscoveryJob.created_at.desc())
    )
    since = datetime.now(timezone.utc) - _FAILURE_MATTERS_FOR
    return [
        _item(
            "scan_failed", str(job.id),
            f"The scan of {job.settings['cidr']} failed." if job.kind is JobKind.REMOTE else "Collecting from this machine failed.",
            [job.error] if job.error else [], [Action(label="Go to discovery", page="discovery", values={"tab": "scan" if job.kind is JobKind.REMOTE else "interfaces"})], since=job.finished_at,
        )
        for job in latest
        if job.status is JobStatus.FAILED and (job.finished_at or job.created_at) > since
    ]  # fmt: skip


def _engagement(session: Session, operation: Operation) -> list[AttentionItem]:
    scope, found = report(session, operation), []
    edit = Action(label="Edit the engagement", form="engagement")
    if scope.window is Window.AFTER:
        why = "Scans are refused. Extend the dates, or archive the operation if the work is done."
        found.append(_item("engagement", "ended", f"The engagement ended on {operation.ends_on}.", [why], [edit]))
    for item in scope.scan_ranges:
        range_ = session.get(DiscoveryScope, item.id)
        if range_ is None or not range_.enabled or item.standing is ScopeStanding.PARTLY_EXCLUDED:
            continue
        how = {
            ScopeStanding.EXCLUDED: "is excluded from the engagement",
            ScopeStanding.OUTSIDE: "is outside the engagement",
        }.get(item.standing, "is only partly inside the engagement")
        found.append(
            _item(
                "engagement", str(item.id), f"The scan range {range_.cidr} {how}.", ["It will not be scanned."],
                [Action(label="Review the scan ranges", page="discovery", values={"tab": "scan"}), edit],
            )
        )  # fmt: skip
    excluded = {item.id for item in scope.hosts if item.standing is ScopeStanding.EXCLUDED}
    if excluded:
        ends = session.scalars(
            select(Tunnel).where(
                Tunnel.target_host_id.in_(excluded),
                Tunnel.review_status != ReviewStatus.REJECTED,
            )
        )
        for tunnel in ends:
            host = session.get(Host, tunnel.target_host_id)
            name = entity_name(session, host) if host else ""
            found.append(
                _item(
                    "engagement", str(tunnel.id), f"A tunnel leads to {name}, which is excluded from the engagement.",
                    ["Nothing here can take a tunnel down. Only the record is shown."],
                    [Action(label="Show the tunnel", page="tunnels", values={"sel": f"tunnel:{tunnel.id}"})],
                    severity="critical", subject=Subject(type="tunnel", id=tunnel.id, name=entity_name(session, tunnel)),
                )
            )  # fmt: skip
    return found


def _unwatched(session: Session, operation_id: uuid.UUID) -> list[AttentionItem]:
    """Important hosts can only be watched from somewhere."""
    hosts = session.scalars(
        select(Host).where(Host.operation_id == operation_id, Host.review_status != ReviewStatus.REJECTED)
    ).all()
    if not any(host.is_important for host in hosts) or any(host.primary_role is HostRole.OPERATOR for host in hosts):
        return []
    why = "Routes are looked for from hosts with the operator role, and there are none."
    return [
        _item(
            "unwatched", "operator", "Routes to important hosts are not being watched.", [why],
            [Action(label="Record your own machine", form="host", values={"primary_role": "operator"}),
             Action(label="Choose a recorded host", page="hosts")],
        )
    ]  # fmt: skip
