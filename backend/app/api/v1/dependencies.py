"""Dependency CRUD, one-hop chain lookup (Phase 2), and transitive
impact analysis (Stage 3.2 of Phase 3)."""
import uuid

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.api.v1.validation import require_in_operation
from app.core.db import get_db
from app.events.bus import record_event
from app.graph.dependency_graph import build_dependency_graph
from app.intelligence.dependency_engine import dependency_impact
from app.models.event import EventSource
from app.models.tunnel import Tunnel
from app.repositories.dependency import DependencyRepository
from app.repositories.tunnel import TunnelRepository
from app.schemas.dependency import DependencyCreate, DependencyImpactResponse, DependencyRead

router = APIRouter(tags=["dependencies"])


@router.post("/dependencies", response_model=DependencyRead, status_code=201)
def create_dependency(payload: DependencyCreate, db: Session = Depends(get_db)) -> DependencyRead:
    dependent = db.get(Tunnel, payload.dependent_tunnel_id)
    if dependent is None:
        raise HTTPException(status_code=404, detail="Dependent tunnel not found")
    require_in_operation(
        db, Tunnel, payload.depends_on_tunnel_id, dependent.operation_id, "Depended-on tunnel"
    )
    if payload.dependent_tunnel_id == payload.depends_on_tunnel_id:
        raise HTTPException(status_code=422, detail="A tunnel cannot depend on itself")
    repo = DependencyRepository(db)
    if repo.list(**payload.model_dump()):
        raise HTTPException(status_code=409, detail="This dependency is already recorded")
    dependency = repo.create(**payload.model_dump())
    record_event(
        db,
        operation_id=dependent.operation_id,
        event_type="dependency_declared",
        source=EventSource.USER,
        payload={"dependency_id": str(dependency.id), **payload.model_dump(mode="json")},
    )
    return DependencyRead.model_validate(dependency)


@router.get("/dependencies", response_model=list[DependencyRead])
def list_dependencies(operation_id: uuid.UUID, db: Session = Depends(get_db)) -> list[DependencyRead]:
    """Every dependency in the operation, for drawing the whole graph."""
    dependencies = DependencyRepository(db).list_for_operation(operation_id)
    return [DependencyRead.model_validate(d) for d in dependencies]


@router.get("/dependencies/{tunnel_id}", response_model=list[DependencyRead])
def get_dependencies(tunnel_id: uuid.UUID, db: Session = Depends(get_db)) -> list[DependencyRead]:
    """One-hop list, unchanged from Phase 2: a nonexistent tunnel_id and
    a real tunnel with no direct dependents both return an empty list.
    Preserved as-is for response compatibility."""
    repo = DependencyRepository(db)
    return [DependencyRead.model_validate(d) for d in repo.list(dependent_tunnel_id=tunnel_id)]


@router.get("/dependencies/{tunnel_id}/impact", response_model=DependencyImpactResponse)
def get_dependency_impact(tunnel_id: uuid.UUID, db: Session = Depends(get_db)) -> DependencyImpactResponse:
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
