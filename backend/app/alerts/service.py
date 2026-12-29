"""The life of an alert: raised, acknowledged, recovered, and raised again on the same row.

Every step is written to the event log with the change, so an alert cannot
appear or go away without a trace.
"""
import uuid
from datetime import datetime, timezone
from typing import Any, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.alerts.conditions import Finding, Key, Verdict, find
from app.events.bus import ACTOR, record_event
from app.ingest.reconcile import lock_operation
from app.models.alert import Alert, AlertStatus
from app.models.event import EventSource
from app.models.operation import Operation, OperationStatus


def _record(session: Session, alert: Alert, event_type: str, source: EventSource, **payload: Any) -> None:
    record_event(
        session,
        operation_id=alert.operation_id,
        event_type=event_type,
        source=source,
        about=alert,
        payload={
            "alert_id": str(alert.id),
            "kind": alert.kind,
            "subject_type": alert.subject_type,
            "subject_id": str(alert.subject_id),
            "name": alert.detail.get("name"),
            "summary": alert.summary,
            "occurrence": alert.occurrences,
            **payload,
        },
    )


def evaluate(session: Session, operation_id: uuid.UUID, now: Optional[datetime] = None) -> int:
    """Bring the alerts of an operation in line with its records. Returns how many changed.

    Does not commit. Doing it twice changes nothing the second time.
    """
    lock_operation(session, operation_id)
    operation = session.get(Operation, operation_id)
    if operation is None or operation.status is OperationStatus.ARCHIVED:
        return 0
    now = now or datetime.now(timezone.utc)
    known: dict[Key, Alert] = {
        (alert.kind, alert.subject_type, alert.subject_id): alert
        for alert in session.scalars(select(Alert).where(Alert.operation_id == operation_id))
    }
    findings = find(session, operation_id, known, now)
    changed = sum(_apply(session, operation_id, known.get(finding.key), finding, now) for finding in findings)
    looked_at = {finding.key for finding in findings}
    for key, alert in known.items():
        if key in looked_at:
            continue
        if alert.status == AlertStatus.WATCHING.value:
            session.delete(alert)
        elif alert.status == AlertStatus.ACTIVE.value:
            # Removed, rejected, switched off or no longer important. Nobody saw it recover.
            alert.status, alert.ended_at = AlertStatus.CLOSED.value, now
            _record(session, alert, "alert_closed", EventSource.SYSTEM)
            changed += 1
    session.flush()
    return changed


def _apply(session: Session, operation_id: uuid.UUID, alert: Optional[Alert], finding: Finding, now: datetime) -> bool:
    active = alert is not None and alert.status == AlertStatus.ACTIVE.value
    if finding.verdict is Verdict.UNDECIDED:
        if alert is not None and active and alert.detail.get("undecided") != finding.detail["undecided"]:
            alert.detail = {**alert.detail, **finding.detail}
        return False
    if finding.verdict is Verdict.WELL:
        if alert is None and finding.remember is None:
            return False
        if alert is None:
            alert = _new(session, operation_id, finding, AlertStatus.WATCHING)
        if finding.remember is not None and any(alert.detail.get(k) != v for k, v in finding.remember.items()):
            alert.detail = {**alert.detail, **finding.remember}
        if not active:
            return False
        alert.status, alert.ended_at = AlertStatus.RECOVERED.value, now
        alert.detail = {name: value for name, value in alert.detail.items() if name != "undecided"}
        _record(session, alert, "alert_recovered", EventSource.SYSTEM)
        return True

    if alert is None:
        alert = _new(session, operation_id, finding, AlertStatus.WATCHING)
    before = set(alert.detail.get("items", ()))
    more = set(finding.detail.get("items", ())) - before
    if alert.summary != finding.summary:
        alert.summary = finding.summary
    if alert.detail != finding.detail:
        alert.detail = finding.detail
    if active and not more:
        return False
    alert.status = AlertStatus.ACTIVE.value
    alert.occurrences += 1
    alert.raised_at = now
    alert.first_raised_at = alert.first_raised_at or now
    alert.ended_at = alert.acknowledged_at = alert.acknowledged_by = None
    session.flush()
    _record(session, alert, "alert_raised", EventSource.SYSTEM, again=alert.occurrences > 1)
    return True


def _new(session: Session, operation_id: uuid.UUID, finding: Finding, status: AlertStatus) -> Alert:
    alert = Alert(
        operation_id=operation_id, kind=finding.kind.value, subject_type=finding.subject_type,
        subject_id=finding.subject_id, status=status.value, summary=finding.summary, detail={}, occurrences=0,
    )  # fmt: skip
    session.add(alert)
    session.flush()
    return alert


def acknowledge(session: Session, operation_id: uuid.UUID, seen: dict[uuid.UUID, int]) -> list[Alert]:
    """Mark the occurrences that were seen. One raised again since stays as it is."""
    lock_operation(session, operation_id)
    alerts = session.scalars(select(Alert).where(Alert.operation_id == operation_id, Alert.id.in_(seen))).all()
    done = []
    for alert in alerts:
        if alert.acknowledged_at is not None or alert.occurrences != seen[alert.id] or not alert.occurrences:
            continue
        alert.acknowledged_at = datetime.now(timezone.utc)
        alert.acknowledged_by = session.info.get(ACTOR)
        session.flush()
        _record(session, alert, "alert_acknowledged", EventSource.USER)
        done.append(alert)
    return done
