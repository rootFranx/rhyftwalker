"""Runs collection in the background, where it can be watched and stopped.

One thread per job with its own database sessions. Progress and the stop
request live on the job row, so nothing is lost if the page is closed.
"""
import asyncio
import logging
import threading
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.discovery.collect_local import CollectionError, collect
from app.discovery.normalise import LocalReport, local_snapshot, probe_snapshot
from app.discovery.probe import ProbeSettings, probe_scope
from app.discovery.engagement import Engagement
from app.discovery.scope import ScopeError, ScopeRules
from app.events.bus import record_event
from app.ingest.reconcile import reconcile
from app.models.discovery import ACTIVE_JOB_STATUSES, DiscoveryJob, DiscoveryScope, JobKind, JobStatus
from app.models.event import EventSource
from app.models.operation import Operation

logger = logging.getLogger(__name__)
SessionFactory = Callable[[], Session]

#: How often a running scan saves progress and looks for a stop request.
_CHECK_SECONDS = 1.0
#: The backend's own machine keeps this key even if its container is rebuilt.
BACKEND_MACHINE = "backend"


def _now() -> datetime:
    return datetime.now(timezone.utc)


def record_job_event(session: Session, job: DiscoveryJob, event_type: str, source: EventSource) -> None:
    record_event(
        session,
        operation_id=job.operation_id,
        event_type=event_type,
        source=source,
        about=job,
        payload={
            "job_id": str(job.id),
            "kind": job.kind.value,
            "target": job.settings.get("cidr"),
            "result": job.result,
            "error": job.error,
        },
    )


def finish(session: Session, job: DiscoveryJob, status: JobStatus) -> None:
    job.status = status
    job.finished_at = _now()
    record_job_event(session, job, f"discovery_{status.value}", EventSource.SYSTEM)


def fail_interrupted_jobs(sessions: SessionFactory) -> int:
    """A job cannot outlive the process that ran it."""
    with sessions() as session:
        jobs = session.scalars(
            select(DiscoveryJob).where(DiscoveryJob.status.in_(ACTIVE_JOB_STATUSES))
        ).all()
        for job in jobs:
            job.error = "The backend restarted while this was running."
            finish(session, job, JobStatus.FAILED)
        session.commit()
        return len(jobs)


class _StopWatch:
    """Saves progress about once a second, and notices when the job must end."""

    def __init__(self, sessions: SessionFactory, job_id: uuid.UUID, scope: "Permission") -> None:
        self._sessions = sessions
        self._job_id = job_id
        self._scope = scope
        self._done = 0
        self.stop = threading.Event()
        self.scope_changed = False

    def progress(self, done: int) -> None:
        self._done = done

    def check(self) -> None:
        with self._sessions() as session:
            job = session.get(DiscoveryJob, self._job_id)
            if job is None or job.stop_requested:
                self.stop.set()
                return
            job.completed = self._done
            if permission_for(session, job.scope_id) != self._scope:
                self.scope_changed = True
                self.stop.set()
            session.commit()

    async def run(self) -> None:
        while not self.stop.is_set():
            await asyncio.sleep(_CHECK_SECONDS)
            await asyncio.to_thread(self.check)


@dataclass(frozen=True)
class Permission:
    """What may be contacted for one scan range, going by it and by the engagement."""

    rules: ScopeRules | None
    network_id: uuid.UUID | None = None
    #: Why there are no rules.
    refusal: str | None = None


def permission_for(session: Session, scope_id: uuid.UUID | None) -> Permission:
    """Read afresh before a scan and during it, so a change to either ends it."""
    scope = session.get(DiscoveryScope, scope_id) if scope_id else None
    if scope is None or not scope.enabled:
        return Permission(None, refusal="The scope was removed or switched off before this started.")
    operation = session.get(Operation, scope.operation_id)
    assert operation is not None
    engagement = Engagement.of(operation)
    if (problem := engagement.why_not_now(_now())) is not None:
        return Permission(None, refusal=problem)
    try:
        return Permission(engagement.rules(scope.cidr, scope.exclusions), scope.network_id)
    except ScopeError as error:
        return Permission(None, refusal=str(error))


class JobRunner:
    def __init__(self, sessions: SessionFactory, *, inline: bool = False) -> None:
        self._sessions = sessions
        self._inline = inline

    def start(self, job_id: uuid.UUID) -> None:
        """Call once the job row is committed."""
        if self._inline:
            self.run(job_id)
            return
        threading.Thread(target=self.run, args=(job_id,), name=f"discovery-{job_id}", daemon=True).start()

    def run(self, job_id: uuid.UUID) -> None:
        try:
            with self._sessions() as session:
                job = session.get(DiscoveryJob, job_id)
                if job is None:
                    return
                if job.stop_requested:
                    finish(session, job, JobStatus.STOPPED)
                    session.commit()
                    return
                job.status = JobStatus.RUNNING
                job.started_at = _now()
                kind = job.kind
                session.commit()
            (self._scan if kind is JobKind.REMOTE else self._local)(job_id)
        except CollectionError as error:
            self._fail(job_id, str(error))
        except Exception as error:
            logger.exception("Discovery job %s failed", job_id)
            self._fail(job_id, f"Unexpected {type(error).__name__}. The backend log has the details.")

    def _fail(self, job_id: uuid.UUID, reason: str) -> None:
        with self._sessions() as session:
            job = session.get(DiscoveryJob, job_id)
            if job is not None:
                job.error = reason
                finish(session, job, JobStatus.FAILED)
                session.commit()

    def _local(self, job_id: uuid.UUID) -> None:
        report = LocalReport.model_validate(collect())  # type: ignore[no-untyped-call]
        with self._sessions() as session:
            job = session.get(DiscoveryJob, job_id)
            if job is None:
                return
            host_id = job.settings.get("host_id")
            snapshot = local_snapshot(
                report,
                host_id=uuid.UUID(host_id) if host_id else None,
                machine=BACKEND_MACHINE,
            )
            job.result = reconcile(session, job.operation_id, snapshot)
            job.warnings = snapshot.warnings
            job.total = job.completed = len(snapshot.interfaces)
            finish(session, job, JobStatus.COMPLETED)
            session.commit()

    def _scan(self, job_id: uuid.UUID) -> None:
        with self._sessions() as session:
            job = session.get(DiscoveryJob, job_id)
            permission = permission_for(session, job.scope_id if job else None)
            rules, network_id = permission.rules, permission.network_id
            if job is None or job.scope_id is None or rules is None or network_id is None:
                raise CollectionError(permission.refusal or "The scope was removed before this started.")
            scope_id = job.scope_id
            saved = job.settings
            settings = ProbeSettings(
                ports=tuple(saved["ports"]),
                timeout_seconds=saved["timeout_seconds"],
                concurrency=saved["concurrency"],
                connections_per_second=saved["connections_per_second"],
                resolve_names=saved["resolve_names"],
            )
            job.total = sum(1 for _ in rules.addresses())
            session.commit()

        watch = _StopWatch(self._sessions, job_id, permission)

        async def scan() -> Any:
            watcher = asyncio.create_task(watch.run())
            try:
                return await probe_scope(
                    rules, settings, on_progress=watch.progress, should_stop=watch.stop.is_set
                )
            finally:
                watcher.cancel()

        report = asyncio.run(scan())
        with self._sessions() as session:
            job = session.get(DiscoveryJob, job_id)
            if job is None:
                return
            job.completed = len(report.probed)
            if watch.scope_changed:
                # Its network may be gone, and the operator no longer allows this range.
                job.error = "The scope was changed or removed while this was running. Nothing was recorded."
                finish(session, job, JobStatus.STOPPED)
                session.commit()
                return
            snapshot = probe_snapshot(
                report, scope_id=scope_id, cidr=str(rules.network), network_id=network_id, observed_at=_now()
            )
            job.result = {**reconcile(session, job.operation_id, snapshot), "answered": len(report.results)}
            job.warnings = snapshot.warnings
            finish(session, job, JobStatus.STOPPED if report.stopped else JobStatus.COMPLETED)
            session.commit()
