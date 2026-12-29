"""Discovery scopes, and the jobs that collect from this machine or a scope."""
import ipaddress
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import PlainTextResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.v1.background import get_job_runner
from app.api.v1.validation import require_in_operation, require_operation
from app.core.db import get_db
from app.discovery import collect_local
from app.discovery.engagement import Engagement
from app.discovery.jobs import JobRunner, finish, permission_for, record_job_event
from app.discovery.normalise import local_snapshot
from app.discovery.scope import ScopeError, ScopeRules
from app.events.bus import record_event
from app.ingest.reconcile import lock_operation, reconcile
from app.ingest.review import confirm_present_fields
from app.models.discovery import ACTIVE_JOB_STATUSES, DiscoveryJob, DiscoveryScope, JobKind, JobStatus
from app.models.event import EventSource
from app.models.host import Host
from app.models.network import Network
from app.models.operation import Operation
from app.models.provenance import ReviewStatus
from app.schemas.discovery import (
    ImportCreate,
    JobCreate,
    JobRead,
    LocalJobCreate,
    ScopeCreate,
    ScopeRead,
    ScopeUpdate,
)

router = APIRouter(prefix="/discovery", tags=["discovery"])


def _rules(cidr: str, exclusions: list[str]) -> ScopeRules:
    try:
        return ScopeRules.parse(cidr, exclusions)
    except ScopeError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error


def _scope_event(db: Session, scope: DiscoveryScope, event_type: str, **payload: object) -> None:
    record_event(
        db,
        operation_id=scope.operation_id,
        event_type=event_type,
        source=EventSource.USER,
        about=scope,
        payload={
            "scope_id": str(scope.id),
            "network_id": str(scope.network_id),
            "cidr": scope.cidr,
            "exclusions": scope.exclusions,
            **payload,
        },
    )


@router.get("/scopes", response_model=list[ScopeRead])
def list_scopes(operation_id: uuid.UUID, db: Session = Depends(get_db, scope="function")) -> list[ScopeRead]:
    scopes = db.scalars(
        select(DiscoveryScope)
        .where(DiscoveryScope.operation_id == operation_id)
        .order_by(DiscoveryScope.created_at, DiscoveryScope.id)
    )
    return [ScopeRead.model_validate(item) for item in scopes]


@router.post("/scopes", response_model=ScopeRead, status_code=201)
def create_scope(payload: ScopeCreate, db: Session = Depends(get_db, scope="function")) -> ScopeRead:
    require_operation(db, payload.operation_id)
    rules = _rules(payload.cidr, payload.exclusions)
    operation = db.get(Operation, payload.operation_id)
    assert operation is not None
    if (problem := Engagement.of(operation).why_not_range(rules.network)) is not None:
        raise HTTPException(status_code=422, detail=problem)
    if payload.network_id is None:
        network = Network(
            operation_id=payload.operation_id, cidr=str(rules.network), label=payload.label
        )
        db.add(network)
    else:
        network = require_in_operation(
            db, Network, payload.network_id, payload.operation_id, "Network"
        )
        whole: Any = ipaddress.ip_network(network.cidr)
        if rules.network.version != whole.version or not rules.network.subnet_of(whole):
            raise HTTPException(
                status_code=422, detail=f"{rules.network} is not inside {network.cidr}"
            )
    # Declaring the range authorised is the operator vouching for the network.
    network.is_target_scope = True
    network.review_status = ReviewStatus.CONFIRMED
    confirm_present_fields(network)
    db.flush()
    scope = DiscoveryScope(
        operation_id=payload.operation_id,
        cidr=str(rules.network),
        exclusions=[str(item) for item in rules.exclusions],
        network_id=network.id,
        enabled=True,
    )
    db.add(scope)
    db.flush()
    _scope_event(db, scope, "scope_added")
    return ScopeRead.model_validate(scope)


def _get_scope(db: Session, scope_id: uuid.UUID) -> DiscoveryScope:
    scope = db.get(DiscoveryScope, scope_id)
    if scope is None:
        raise HTTPException(status_code=404, detail="Scope not found")
    return scope


@router.patch("/scopes/{scope_id}", response_model=ScopeRead)
def update_scope(
    scope_id: uuid.UUID, payload: ScopeUpdate, db: Session = Depends(get_db, scope="function")
) -> ScopeRead:
    scope = _get_scope(db, scope_id)
    if payload.exclusions is not None:
        rules = _rules(scope.cidr, payload.exclusions)
        scope.exclusions = [str(item) for item in rules.exclusions]
    if payload.enabled is not None:
        scope.enabled = payload.enabled
    if db.is_modified(scope):
        db.flush()
        _scope_event(db, scope, "scope_updated", enabled=scope.enabled)
    return ScopeRead.model_validate(scope)


@router.delete("/scopes/{scope_id}", status_code=204)
def delete_scope(scope_id: uuid.UUID, db: Session = Depends(get_db, scope="function")) -> None:
    """Withdraws the authorisation. What was discovered under it stays recorded."""
    scope = _get_scope(db, scope_id)
    _scope_event(db, scope, "scope_removed")
    db.delete(scope)
    db.flush()


@router.get("/jobs", response_model=list[JobRead])
def list_jobs(operation_id: uuid.UUID, db: Session = Depends(get_db, scope="function")) -> list[JobRead]:
    """The latest 50, newest first."""
    jobs = db.scalars(
        select(DiscoveryJob)
        .where(DiscoveryJob.operation_id == operation_id)
        .order_by(DiscoveryJob.created_at.desc(), DiscoveryJob.id)
        .limit(50)
    )
    return [JobRead.model_validate(item) for item in jobs]


def _get_job(db: Session, job_id: uuid.UUID) -> DiscoveryJob:
    job = db.get(DiscoveryJob, job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Job not found")
    return job


@router.get("/jobs/{job_id}", response_model=JobRead)
def get_job(job_id: uuid.UUID, db: Session = Depends(get_db, scope="function")) -> JobRead:
    return JobRead.model_validate(_get_job(db, job_id))


@router.post("/jobs", response_model=JobRead, status_code=202)
def start_job(
    payload: JobCreate, db: Session = Depends(get_db, scope="function"), runner: JobRunner = Depends(get_job_runner)
) -> JobRead:
    require_operation(db, payload.operation_id)
    lock_operation(db, payload.operation_id)
    running = db.scalars(
        select(DiscoveryJob.id).where(
            DiscoveryJob.operation_id == payload.operation_id,
            DiscoveryJob.status.in_(ACTIVE_JOB_STATUSES),
        )
    ).first()
    if running is not None:
        raise HTTPException(status_code=409, detail="A discovery job is already running")
    if isinstance(payload, LocalJobCreate):
        if payload.host_id is not None:
            require_in_operation(db, Host, payload.host_id, payload.operation_id, "Host")
        job = DiscoveryJob(
            operation_id=payload.operation_id,
            kind=JobKind.LOCAL,
            settings={"host_id": str(payload.host_id) if payload.host_id else None},
        )
    else:
        scope = require_in_operation(
            db, DiscoveryScope, payload.scope_id, payload.operation_id, "Scope"
        )
        if not scope.enabled:
            raise HTTPException(status_code=422, detail="This scope is switched off")
        # The runner asks again, and keeps asking while it runs.
        permission = permission_for(db, scope.id)
        if permission.rules is None:
            raise HTTPException(status_code=422, detail=permission.refusal)
        job = DiscoveryJob(
            operation_id=payload.operation_id,
            kind=JobKind.REMOTE,
            scope_id=scope.id,
            settings={
                **payload.options.model_dump(),
                "cidr": scope.cidr,
                # Together with those of the engagement.
                "exclusions": [str(item) for item in permission.rules.exclusions],
            },
        )
    db.add(job)
    db.flush()
    record_job_event(db, job, "discovery_started", EventSource.USER)
    # Committed before the runner starts, because it reads the row in its own session.
    db.commit()
    runner.start(job.id)
    db.refresh(job)
    return JobRead.model_validate(job)


@router.post("/jobs/{job_id}/stop", response_model=JobRead)
def stop_job(job_id: uuid.UUID, db: Session = Depends(get_db, scope="function")) -> JobRead:
    """Takes effect within about a second. Hosts found by then are kept."""
    job = _get_job(db, job_id)
    if job.status not in ACTIVE_JOB_STATUSES:
        raise HTTPException(status_code=409, detail="This job has already finished")
    if not job.stop_requested:
        job.stop_requested = True
        record_job_event(db, job, "discovery_stop_requested", EventSource.USER)
    return JobRead.model_validate(job)


@router.get("/collector", response_class=PlainTextResponse)
def download_collector() -> PlainTextResponse:
    """The local collector as a file, to run on another machine."""
    return PlainTextResponse(
        Path(collect_local.__file__).read_text("utf-8"),
        headers={"Content-Disposition": 'attachment; filename="collect_local.py"'},
    )


@router.post("/imports", response_model=JobRead, status_code=201)
def import_report(payload: ImportCreate, db: Session = Depends(get_db, scope="function")) -> JobRead:
    """Record the output of the collector run on another machine."""
    require_operation(db, payload.operation_id)
    if payload.host_id is not None:
        require_in_operation(db, Host, payload.host_id, payload.operation_id, "Host")
    now = datetime.now(timezone.utc)
    snapshot = local_snapshot(
        payload.report,
        host_id=payload.host_id,
        # A clock running ahead must not make the report look newer than now.
        observed_at=min(payload.report.collected_at, now),
    )
    job = DiscoveryJob(
        operation_id=payload.operation_id,
        kind=JobKind.IMPORT,
        settings={"hostname": payload.report.hostname},
        warnings=snapshot.warnings,
        started_at=now,
        total=len(snapshot.interfaces),
        completed=len(snapshot.interfaces),
    )
    db.add(job)
    db.flush()
    job.result = reconcile(db, payload.operation_id, snapshot)
    finish(db, job, JobStatus.COMPLETED)
    db.flush()
    return JobRead.model_validate(job)
