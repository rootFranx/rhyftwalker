"""The part of the event log that tells what happened, in words.

Single records that were added are counted by day. Everything that changed what
could be reached, or that needed somebody, is listed.
"""
import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.event import Event
from app.reporting.leave_out import LeaveOut, scrub
from app.reporting.records import Records

#: The latest that are printed.
LIMIT = 150
_COUNTED = {
    "host_added": ("host", "recorded by hand"),
    "network_added": ("network", "recorded by hand"),
    "interface_added": ("interface", "recorded by hand"),
    "route_added": ("routing table entry", "recorded by hand"),
    "record_discovered": ("record", "discovered by a scan or tool"),
    "record_missing": ("record", "no longer seen by a source"),
    "note_added": ("note", "written"),
}
_TOLD = {
    "operation_created", "operation_renamed", "operation_archived", "operation_restored", "engagement_updated",
    "tunnel_declared", "tunnel_state_reported", "dependency_declared", "dependency_removed", "alert_raised",
    "alert_recovered", "alert_closed", "discovery_completed", "discovery_stopped", "discovery_failed",
    "integration_added", "integration_removed", "integration_online", "integration_offline", "record_removed",
    "records_merged", "record_rejected", "conflict_settled",
}  # fmt: skip


@dataclass
class Entry:
    at: datetime
    text: str
    by: str


def timeline(session: Session, records: Records, leave: frozenset[LeaveOut]) -> tuple[list[Entry], int]:
    """Oldest first, and how many earlier ones were not kept."""
    stmt = select(Event).where(Event.operation_id == records.operation.id, Event.event_type.in_([*_COUNTED, *_TOLD]))
    if records.latest_event is not None:
        stmt = stmt.where(Event.id <= records.latest_event)
    found: list[Entry] = []
    states: dict[str, str] = {}
    counts: dict[tuple[str, str], tuple[Entry, int]] = {}
    for event in session.scalars(stmt.order_by(Event.occurred_at, Event.id)):
        by = "" if LeaveOut.PEOPLE in leave else event.actor or event.source.value
        payload = scrub(event.payload, leave)
        if event.event_type in _COUNTED:
            key = (event.occurred_at.date().isoformat(), event.event_type)
            if key not in counts:
                entry = Entry(event.occurred_at, "", by)
                counts[key] = (entry, 0)
                found.append(entry)
            entry, number = counts[key]
            noun, what = _COUNTED[event.event_type]
            entry.text = f"{number + 1} {noun if number == 0 else _many(noun)} {what} that day"
            counts[key] = (entry, number + 1)
            continue
        if event.event_type == "tunnel_state_reported":
            id_, state = str(payload.get("tunnel_id")), str(payload.get("reported_state"))
            # Tools repeat themselves every few seconds. Only a change is news.
            if payload.get("applied") is False or states.get(id_) == state:
                continue
            states[id_] = state
        found.append(Entry(event.occurred_at, _words(event, payload, records), by))
    return found[-LIMIT:], max(0, len(found) - LIMIT)


def _many(noun: str) -> str:
    return "routing table entries" if noun.endswith("entry") else f"{noun}s"


def _id(value: Any) -> Optional[uuid.UUID]:
    try:
        return uuid.UUID(str(value))
    except ValueError:
        return None


def _words(event: Event, p: dict[str, Any], records: Records) -> str:
    kind = event.event_type
    name = p.get("name") or "a record"
    type_ = str(p.get("entity_type") or event.entity_type or "record").replace("_", " ")

    def tunnel(field: str) -> str:
        return records.tunnel_name(_id(p.get(field)))

    if kind == "tunnel_state_reported":
        who = f" by {p['reporter']}" if p.get("reporter") else ""
        return f"{tunnel('tunnel_id')} reported {p.get('reported_state')}{who}"
    if kind == "tunnel_declared":
        return f"Tunnel {tunnel('tunnel_id')} recorded"
    if kind == "dependency_declared":
        return f"{tunnel('dependent_tunnel_id')} recorded as depending on {tunnel('depends_on_tunnel_id')}"
    if kind == "dependency_removed":
        return f"Dependency removed: {name}"
    if kind.startswith("alert_"):
        said = {"alert_raised": "Alert", "alert_recovered": "Alert over", "alert_closed": "Alert closed"}[kind]
        return f"{said}: {p.get('summary')}"
    if kind.startswith("discovery_"):
        job = {"remote": f"Scan of {p.get('target')}", "local": "Collection from the operator machine"}.get(str(p.get("kind")), "Import of a collected file")
        return f"{job} {'finished' if kind.endswith('completed') else kind.removeprefix('discovery_')}"
    if kind.startswith("integration_"):
        did = {"added": "connected", "removed": "disconnected from RHYFTWALKER", "online": "is answering", "offline": "stopped answering, its tunnels became unknown"}
        return f"Tool {name} {did[kind.removeprefix('integration_')]}"
    if kind == "engagement_updated":
        fields = ", ".join(field.replace("_", " ") for field in p.get("changes") or {})
        return f"Engagement details changed{': ' + fields if fields else ''}"
    if kind == "record_removed":
        return f"{type_.capitalize()} {name} removed"
    if kind == "records_merged":
        return f"{p.get('merged_name')} merged into {name}"
    if kind == "record_rejected":
        return f"{type_.capitalize()} {name} rejected"
    if kind == "conflict_settled":
        return f"{type_.capitalize()} {name}: {p.get('kept')} {str(p.get('field')).removesuffix('_id').replace('_', ' ')} kept"
    return {
        "operation_created": "Operation created", "operation_renamed": "Operation renamed",
        "operation_archived": "Operation archived", "operation_restored": "Operation restored",
    }[kind]  # fmt: skip
