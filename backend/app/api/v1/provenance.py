"""Where records came from, and the operator's decisions about them."""
import uuid
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.v1.validation import require_in_operation, require_operation
from app.core.db import get_db
from app.ingest.reconcile import MODELS
from app.ingest.review import (
    ReviewError,
    accept,
    merge_hosts,
    merge_networks,
    operation_of,
    reject,
    settle_conflict,
)
from app.models.host import Host
from app.models.network import Network
from app.models.provenance import EntityType, Observation, ReviewStatus
from app.models.routing import RoutingEntry
from app.schemas.host import HostRead
from app.schemas.network import NetworkRead
from app.schemas.provenance import (
    MergeRequest,
    ObservationRead,
    ReviewRequest,
    RoutingEntryRead,
    SettleRequest,
)

router = APIRouter(tags=["provenance"])


@router.get("/observations", response_model=list[ObservationRead])
def list_observations(
    operation_id: uuid.UUID, entity_id: uuid.UUID | None = None, db: Session = Depends(get_db, scope="function")
) -> list[ObservationRead]:
    stmt = select(Observation).where(Observation.operation_id == operation_id)
    if entity_id is not None:
        stmt = stmt.where(Observation.entity_id == entity_id)
    stmt = stmt.order_by(Observation.first_observed_at, Observation.id)
    return [ObservationRead.model_validate(item) for item in db.scalars(stmt)]


@router.post("/observations/{observation_id}/settle", response_model=ObservationRead)
def settle(
    observation_id: uuid.UUID, payload: SettleRequest, db: Session = Depends(get_db, scope="function")
) -> ObservationRead:
    """Decide between a recorded value and the different one a source reports."""
    observation = db.get(Observation, observation_id)
    if observation is None:
        raise HTTPException(status_code=404, detail="Observation not found")
    try:
        settle_conflict(db, observation, payload.field, payload.use == "reported")
    except ReviewError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    return ObservationRead.model_validate(observation)


@router.get("/routing-entries", response_model=list[RoutingEntryRead])
def list_routing_entries(
    operation_id: uuid.UUID, include_rejected: bool = False, db: Session = Depends(get_db, scope="function")
) -> list[RoutingEntryRead]:
    stmt = (
        select(RoutingEntry)
        .join(Host, RoutingEntry.host_id == Host.id)
        .where(Host.operation_id == operation_id)
        .order_by(RoutingEntry.created_at, RoutingEntry.id)
    )
    if not include_rejected:
        stmt = stmt.where(RoutingEntry.review_status != ReviewStatus.REJECTED)
    return [RoutingEntryRead.model_validate(item) for item in db.scalars(stmt)]


@router.post("/review")
def review(payload: ReviewRequest, db: Session = Depends(get_db, scope="function")) -> dict[str, int]:
    """Accept or reject records. All of them, or none if any cannot be."""
    require_operation(db, payload.operation_id)
    entities: list[tuple[EntityType, Any]] = []
    for item in payload.items:
        entity = db.get(MODELS[item.type], item.id)
        if entity is None or operation_of(db, entity) != payload.operation_id:
            raise HTTPException(status_code=404, detail=f"{item.type.value.capitalize()} not found")
        entities.append((item.type, entity))
    decide = accept if payload.action == "accept" else reject
    try:
        changed = sum(decide(db, type_, entity) for type_, entity in entities)
    except ReviewError as error:
        # The session dependency rolls back when this leaves the endpoint.
        raise HTTPException(status_code=409, detail=str(error)) from error
    return {"changed": changed}


def _pair(db: Session, model: Any, keep_id: uuid.UUID, duplicate_id: uuid.UUID, label: str) -> tuple[Any, Any]:
    keep = db.get(model, keep_id)
    if keep is None:
        raise HTTPException(status_code=404, detail=f"{label} not found")
    if keep_id == duplicate_id:
        raise HTTPException(status_code=422, detail="Choose two different records")
    return keep, require_in_operation(db, model, duplicate_id, keep.operation_id, label)


@router.post("/hosts/{host_id}/merge", response_model=HostRead)
def merge_into_host(
    host_id: uuid.UUID, payload: MergeRequest, db: Session = Depends(get_db, scope="function")
) -> HostRead:
    """State that two records are one machine. Keeps this one."""
    keep, duplicate = _pair(db, Host, host_id, payload.duplicate_id, "Host")
    try:
        merge_hosts(db, keep, duplicate)
    except ReviewError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    return HostRead.model_validate(keep)


@router.post("/networks/{network_id}/merge", response_model=NetworkRead)
def merge_into_network(
    network_id: uuid.UUID, payload: MergeRequest, db: Session = Depends(get_db, scope="function")
) -> NetworkRead:
    """State that two records of one range are the same network. Keeps this one."""
    keep, duplicate = _pair(db, Network, network_id, payload.duplicate_id, "Network")
    try:
        merge_networks(db, keep, duplicate)
    except ReviewError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    return NetworkRead.model_validate(keep)
