"""An operation as JSON, and its inventories as CSV.

Both use the ids of the API, so a row in one can be found in the other.
"""
import csv
import io
from collections.abc import Iterable
from datetime import datetime, timezone
from typing import Any, Literal, get_args

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import __version__
from app.alerts.attention import read_alert
from app.models.alert import AlertKind
from app.models.event import Event
from app.models.operation import Operation
from app.reporting.leave_out import NAMES, LeaveOut, scrub
from app.reporting.records import Records, ports, read, tunnel_kind
from app.schemas.dependency import DependencyRead
from app.schemas.discovery import JobRead, ScopeRead
from app.schemas.event import EventRead
from app.schemas.host import HostRead
from app.schemas.integration import IntegrationRead
from app.schemas.network import NetworkInterfaceRead, NetworkRead
from app.schemas.note import NoteRead
from app.schemas.operation import OperationRead
from app.schemas.provenance import ObservationRead
from app.schemas.routing import RoutingEntryRead
from app.schemas.tunnel import TunnelRead

FORMAT = "rhyftwalker-export"
#: Raised when a reader of the last version would misread this one.
FORMAT_VERSION = 1

Table = Literal["hosts", "networks", "interfaces", "tunnels", "routes", "dependencies", "ports", "notes", "events"]
TABLES: tuple[Table, ...] = get_args(Table)
#: Which tables disappear with what is left out.
NEEDS: dict[str, LeaveOut] = {"ports": LeaveOut.EVIDENCE, "notes": LeaveOut.NOTES, "events": LeaveOut.EVENTS}

Row = dict[str, Any]


def _dump(schema: type[BaseModel], items: Iterable[Any]) -> list[Row]:
    return [schema.model_validate(item).model_dump(mode="json") for item in items]


def _events(session: Session, records: Records) -> list[Row]:
    if records.latest_event is None:
        return []
    stmt = select(Event).where(Event.operation_id == records.operation.id, Event.id <= records.latest_event)
    rows = _dump(EventRead, session.scalars(stmt.order_by(Event.id)))
    for row in rows:
        # What a tool answered when it failed can repeat where it is.
        if row["event_type"].startswith("integration_"):
            row["payload"].pop("error", None)
    return rows


def _alerts(records: Records, leave: frozenset[LeaveOut]) -> list[Row]:
    rows = [read_alert(alert).model_dump(mode="json") for alert in records.alerts]
    for row in rows:
        if row["kind"] == AlertKind.TOOL_SILENT.value:
            row["detail"].pop("error", None)
        if LeaveOut.EVIDENCE in leave:
            row["detail"].pop("items", None)  # Tells disagreements apart by what was reported.
    return rows


def _references(records: Records, rows: list[Row]) -> list[Row]:
    """A rejected network or tunnel is not in the export, so nothing may point at it."""
    networks, tunnels = {str(id_) for id_ in records.networks}, {str(id_) for id_ in records.tunnels}
    for row in rows:
        for field, known in (("network_id", networks), ("tunnel_id", tunnels)):
            if row.get(field) is not None and row[field] not in known:
                row[field] = None
    return rows


def as_json(session: Session, operation: Operation, leave: frozenset[LeaveOut]) -> Row:
    records = read(session, operation)
    tools = _dump(IntegrationRead, records.tools)
    for tool in tools:
        for field in ("last_error", "warnings"):
            tool.pop(field)
    content: Row = {
        "operation": OperationRead.model_validate(operation).model_dump(mode="json"),
        "networks": _dump(NetworkRead, records.networks.values()),
        "hosts": _dump(HostRead, records.hosts.values()),
        "interfaces": _references(records, _dump(NetworkInterfaceRead, records.interfaces.values())),
        "tunnels": _dump(TunnelRead, records.tunnels.values()),
        "routing_entries": _references(records, _dump(RoutingEntryRead, records.routes.values())),
        "dependencies": _dump(DependencyRead, records.dependencies),
        "alerts": _alerts(records, leave),
        "scan_ranges": _dump(ScopeRead, records.scan_ranges),
        "scans": _dump(JobRead, records.scans),
        "tools": tools,
    }
    if LeaveOut.EVIDENCE not in leave:
        content["observations"] = _dump(ObservationRead, records.observations)
    if LeaveOut.NOTES not in leave:
        content["notes"] = _dump(NoteRead, records.notes)
    if LeaveOut.EVENTS not in leave:
        content["events"] = _events(session, records)
    head = {
        "format": FORMAT,
        "format_version": FORMAT_VERSION,
        "made_by": f"RHYFTWALKER {__version__}",
        "made_at": datetime.now(timezone.utc).isoformat(),
        #: Compare it with a later export to see whether anything happened since.
        "latest_event_id": records.latest_event,
        "left_out": sorted(item.value for item in leave),
        "never_included": ["rejected records, though the history still mentions them", "connection settings and errors of tools", "sessions and tokens"],
        "rejected_records": records.rejected,
        "counts": {name: len(items) for name, items in content.items() if isinstance(items, list)},
    }
    # One by one: a list may have the name of a field that is left out, as the notes do.
    return {**head, **{name: scrub(items, leave) for name, items in content.items()}}


# -- tables ------------------------------------------------------------------

_KNOWN = ["evidence_source", "review_status", "last_observed_at", "is_stale"]
_DATES = ["created_at", "updated_at"]
COLUMNS: dict[str, list[str]] = {
    "hosts": ["id", "name", "hostname", "observed_name", "primary_role", "is_important", "addresses", *_KNOWN, *_DATES],
    "networks": ["id", "cidr", "label", "is_target_scope", "hosts", *_KNOWN, *_DATES],
    "interfaces": ["id", "host_id", "host_name", "network_id", "network_name", "ip_address", "interface_name", "mac_address", *_KNOWN, *_DATES],
    "tunnels": [
        "id", "name", "source_host_id", "source_host_name", "target_host_id", "target_host_name", "kind", "technology",
        "tunnel_type", "state", "state_updated_at", "last_verified_at", "listener_address", "listener_port",
        "listener_protocol", "forwards_to", *_KNOWN, *_DATES,
    ],
    "routes": [
        "id", "host_id", "host_name", "destination", "gateway", "interface_name", "metric", "network_id", "network_name",
        "tunnel_id", "tunnel_name", "protocol", *_KNOWN, *_DATES,
    ],
    "dependencies": ["id", "dependent_tunnel_id", "dependent_tunnel_name", "depends_on_tunnel_id", "depends_on_tunnel_name", "dependency_type", "created_at"],
    "ports": ["host_id", "host_name", "port", "answer", "source_name", "observation_id", "last_observed_at", "missing_since"],
    "notes": ["id", "entity_type", "entity_id", "entity_name", "body", "author", "created_at", "edited_at"],
    "events": ["id", "occurred_at", "ingested_at", "event_type", "source", "actor", "entity_type", "entity_id"],
}  # fmt: skip


def _rows(session: Session, r: Records, table: Table) -> list[Row]:
    if table == "hosts":
        addresses = {id_: [i.ip_address for i in items] for id_, items in r.interfaces_of().items()}
        return [
            {**row, "name": r.host_name(id_), "addresses": " ".join(addresses.get(id_, []))}
            for id_, row in zip(r.hosts, _dump(HostRead, r.hosts.values()))
        ]
    if table == "networks":
        members: dict[Any, set[Any]] = {}
        for item in r.interfaces.values():
            members.setdefault(item.network_id, set()).add(item.host_id)
        return [
            {**row, "hosts": len(members.get(id_, ()))} for id_, row in zip(r.networks, _dump(NetworkRead, r.networks.values()))
        ]
    if table == "interfaces":
        return [
            {**row, "host_name": r.host_name(item.host_id), "network_name": r.network_name(item.network_id)}
            for item, row in zip(r.interfaces.values(), _references(r, _dump(NetworkInterfaceRead, r.interfaces.values())))
        ]
    if table == "tunnels":
        return [
            {
                **row, "name": r.tunnel_name(item.id), "kind": tunnel_kind(item),
                "source_host_name": r.host_name(item.source_host_id),
                "target_host_name": r.host_name(item.target_host_id) if item.target_host_id else None,
            }
            for item, row in zip(r.tunnels.values(), _dump(TunnelRead, r.tunnels.values()))
        ]  # fmt: skip
    if table == "routes":
        return [
            {
                **row, "host_name": r.host_name(item.host_id), "network_name": r.network_name(item.network_id),
                "tunnel_name": r.tunnel_name(item.tunnel_id) if item.tunnel_id in r.tunnels else None,
            }
            for item, row in zip(r.routes.values(), _references(r, _dump(RoutingEntryRead, r.routes.values())))
        ]  # fmt: skip
    if table == "dependencies":
        return [
            {
                **row, "dependent_tunnel_name": r.tunnel_name(item.dependent_tunnel_id),
                "depends_on_tunnel_name": r.tunnel_name(item.depends_on_tunnel_id),
            }
            for item, row in zip(r.dependencies, _dump(DependencyRead, r.dependencies))
        ]  # fmt: skip
    if table == "ports":
        return [
            {
                "host_id": found.host_id, "host_name": r.host_name(found.host_id), "port": port, "answer": answer,
                "source_name": found.observation.source_name, "observation_id": found.observation.id,
                "last_observed_at": found.observation.last_observed_at.isoformat(),
                "missing_since": found.observation.missing_since.isoformat() if found.observation.missing_since else None,
            }
            for found in ports(r)
            for answer, numbers in (("open", found.open), ("refused", found.refused))
            for port in numbers
        ]  # fmt: skip
    if table == "notes":
        return [
            {**row, "entity_name": r.name_of(item.entity_type, item.entity_id)} for item, row in zip(r.notes, _dump(NoteRead, r.notes))
        ]
    return _events(session, r)


def _cell(value: Any) -> Any:
    """Names come from machines that may be hostile, and a spreadsheet runs what looks like a formula."""
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, str) and value.lstrip()[:1] in ("=", "+", "-", "@") or isinstance(value, str) and value[:1] in ("\t", "\r", "\n"):
        return f"'{value}"
    return value


def as_csv(session: Session, operation: Operation, table: Table, leave: frozenset[LeaveOut]) -> str:
    rows = scrub(_rows(session, read(session, operation), table), leave)
    # Goes by the rules and not by the rows, so that an empty table has the right columns too.
    columns = list(scrub(dict.fromkeys(COLUMNS[table]), leave))
    out = io.StringIO(newline="")
    writer = csv.DictWriter(out, columns, extrasaction="ignore", lineterminator="\r\n")
    writer.writeheader()
    for row in rows:
        writer.writerow({name: _cell(row.get(name)) for name in columns})
    # Without the mark, Excel takes accents and arrows for something else.
    return "\ufeff" + out.getvalue()


def left_out_names(leave: frozenset[LeaveOut]) -> list[str]:
    return [NAMES[item] for item in LeaveOut if item in leave]
