"""Dependencies between tunnels, and what a failure would take down."""
import uuid
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.api.v1.validation import require_in_operation
from app.core.db import get_db
from app.events.bus import record_event
from app.graph.dependency_graph import build_dependency_graph
from app.intelligence.dependency_engine import dependency_impact
from app.ingest.reconcile import entity_name, jsonable, snapshot_of
from app.models.dependency import Dependency, DependencyType
from app.models.event import EventSource
from app.models.tunnel import Tunnel
from app.repositories.dependency import DependencyRepository
from app.repositories.tunnel import TunnelRepository
from app.schemas.dependency import (
    DependencyCreate,
    DependencyImpactResponse,
    DependencyRead,
    DependencyUpdate,
)

router = APIRouter(tags=["dependencies"])


def _check(db: Session, dependent_id: uuid.UUID, depends_on_id: uuid.UUID, type_: DependencyType) -> Tunnel:
    """The rules a dependency has to meet, whether new or corrected."""
    dependent = db.get(Tunnel, dependent_id)
    if dependent is None:
        raise HTTPException(status_code=404, detail="Dependent tunnel not found")
    require_in_operation(db, Tunnel, depends_on_id, dependent.operation_id, "Depended-on tunnel")
    if dependent_id == depends_on_id:
        raise HTTPException(status_code=422, detail="A tunnel cannot depend on itself")
    if DependencyRepository(db).list(
        dependent_tunnel_id=dependent_id, depends_on_tunnel_id=depends_on_id, dependency_type=type_
    ):
        raise HTTPException(status_code=409, detail="This dependency is already recorded")
    return dependent


def _event(db: Session, event_type: str, dependency: Dependency, operation_id: uuid.UUID, **payload: Any) -> None:
    record_event(
        db,
        operation_id=operation_id,
        event_type=event_type,
        source=EventSource.USER,
        about=dependency,
        payload={
            "dependency_id": str(dependency.id),
            "dependent_tunnel_id": str(dependency.dependent_tunnel_id),
            "depends_on_tunnel_id": str(dependency.depends_on_tunnel_id),
            "dependency_type": dependency.dependency_type.value,
            "name": entity_name(db, dependency),
            **payload,
        },
    )


@router.post("/dependencies", response_model=DependencyRead, status_code=201)
def create_dependency(payload: DependencyCreate, db: Session = Depends(get_db, scope="function")) -> DependencyRead:
    dependent = _check(
        db, payload.dependent_tunnel_id, payload.depends_on_tunnel_id, payload.dependency_type
    )
    dependency = DependencyRepository(db).create(**payload.model_dump())
    _event(db, "dependency_declared", dependency, dependent.operation_id)
    return DependencyRead.model_validate(dependency)


def _get(db: Session, dependency_id: uuid.UUID) -> tuple[Dependency, uuid.UUID]:
    dependency = DependencyRepository(db).get(dependency_id)
    if dependency is None:
        raise HTTPException(status_code=404, detail="Dependency not found")
    return dependency, dependency.dependent_tunnel.operation_id


@router.patch("/dependencies/{dependency_id}", response_model=DependencyRead)
def update_dependency(
    dependency_id: uuid.UUID, payload: DependencyUpdate, db: Session = Depends(get_db, scope="function")
) -> DependencyRead:
    dependency, operation_id = _get(db, dependency_id)
    changed = {
        key: value
        for key, value in payload.model_dump(exclude_none=True).items()
        if getattr(dependency, key) != value
    }
    if not changed:
        return DependencyRead.model_validate(dependency)
    merged = {**DependencyRead.model_validate(dependency).model_dump(), **changed}
    dependent = _check(
        db, merged["dependent_tunnel_id"], merged["depends_on_tunnel_id"], merged["dependency_type"]
    )
    if dependent.operation_id != operation_id:
        raise HTTPException(status_code=422, detail="Dependent tunnel belongs to a different operation")
    previous = {key: jsonable(getattr(dependency, key)) for key in changed}
    for key, value in changed.items():
        setattr(dependency, key, value)
    db.flush()
    changes = {key: jsonable(value) for key, value in changed.items()}
    _event(db, "dependency_updated", dependency, operation_id, changes=changes, previous=previous)
    return DependencyRead.model_validate(dependency)


@router.delete("/dependencies/{dependency_id}", status_code=204)
def delete_dependency(dependency_id: uuid.UUID, db: Session = Depends(get_db, scope="function")) -> None:
    """Removes the link only. Both tunnels stay as they are."""
    dependency, operation_id = _get(db, dependency_id)
    _event(db, "dependency_removed", dependency, operation_id, record=snapshot_of(dependency))
    db.delete(dependency)
    db.flush()


@router.get("/dependencies", response_model=list[DependencyRead])
def list_dependencies(operation_id: uuid.UUID, db: Session = Depends(get_db, scope="function")) -> list[DependencyRead]:
    """Every dependency in the operation, for drawing the whole graph."""
    dependencies = DependencyRepository(db).list_for_operation(operation_id)
    return [DependencyRead.model_validate(d) for d in dependencies]


@router.get("/dependencies/{tunnel_id}", response_model=list[DependencyRead])
def get_dependencies(tunnel_id: uuid.UUID, db: Session = Depends(get_db, scope="function")) -> list[DependencyRead]:
    """One-hop list, unchanged from Phase 2: a nonexistent tunnel_id and
    a real tunnel with no direct dependents both return an empty list.
    Preserved as-is for response compatibility."""
    repo = DependencyRepository(db)
    return [DependencyRead.model_validate(d) for d in repo.list(dependent_tunnel_id=tunnel_id)]


@router.get("/dependencies/{tunnel_id}/impact", response_model=DependencyImpactResponse)
def get_dependency_impact(tunnel_id: uuid.UUID, db: Session = Depends(get_db, scope="function")) -> DependencyImpactResponse:
    """Full transitive impact, unlike the one-hop endpoint above.

    Deliberately does 404 here, unlike /dependencies/{tunnel_id}: that
    endpoint has always treated "no rows found" and "tunnel doesn't
    exist" as the same empty-list response (a Phase 2 behaviour this
    change does not touch), but a transitive-impact query needs to know
    which operation's dependency graph to build, which means looking the
    tunnel up regardless -- so distinguishing "doesn't exist" (404) from
    "exists, impacts nothing" (200, empty list) costs nothing extra here
    and is more honest than it would be to retrofit onto the older
    endpoint.
    """
    tunnel_repo = TunnelRepository(db)
    tunnel = tunnel_repo.get(tunnel_id)
    if tunnel is None:
        raise HTTPException(status_code=404, detail="Tunnel not found")

    graph = build_dependency_graph(db, tunnel.operation_id)
    impacted = dependency_impact(graph, str(tunnel_id))
    return DependencyImpactResponse(
        tunnel_id=tunnel_id,
        impacted_tunnel_ids=sorted(uuid.UUID(tid) for tid in impacted),
    )
