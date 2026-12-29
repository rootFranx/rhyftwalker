"""Route intelligence: what the records say about getting from one place to another.

/trace and /reach answer in full, with the evidence. The other four ask from
host to host and keep the form they had before networks were part of the answer.
"""
import uuid
from typing import Any, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.routing.engine import Engine, UnknownPlaceError
from app.schemas.route import (
    RouteAlternativesResponse,
    RouteAnalyzeRequest,
    RouteAnalyzeResponse,
    RouteReach,
    RouteTrace,
    SinglePointsOfFailureResponse,
)

router = APIRouter(prefix="/routes", tags=["routes"])

Place = Query(max_length=300, description="host:<id> or network:<id>")


@router.get("/trace", response_model=RouteTrace)
def trace(
    operation_id: uuid.UUID,
    source: str = Place,
    destination: str = Query(
        min_length=1, max_length=300, description="host:<id>, network:<id>, an address, a range or a hostname"
    ),
    port: Optional[int] = Query(default=None, ge=1, le=65535),
    protocol: Literal["tcp", "udp"] = "tcp",
    k: int = Query(default=5, ge=1, le=20, description="Most routes to return for each meaning."),
    db: Session = Depends(get_db, scope="function"),
) -> RouteTrace:
    """Every route to a destination, each step with its evidence, or why there is none.

    An address or a name can fit several records. All of them are answered;
    none is chosen.
    """
    try:
        return Engine.of(db, operation_id).trace(source, destination, port=port, protocol=protocol, count=k)
    except UnknownPlaceError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error


@router.get("/reach", response_model=RouteReach)
def reach(
    operation_id: uuid.UUID, source: str = Place, db: Session = Depends(get_db, scope="function")
) -> RouteReach:
    """Every host and network of the operation, and whether the source can reach it."""
    try:
        return Engine.of(db, operation_id).reach(source)
    except UnknownPlaceError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error


@router.post("/analyze", response_model=RouteAnalyzeResponse)
def analyze_route(payload: RouteAnalyzeRequest, db: Session = Depends(get_db, scope="function")) -> RouteAnalyzeResponse:
    found = _alternatives(db, payload.operation_id, payload.source_host_id, payload.destination_host_id, 1)
    best = found.alternatives[0] if found.alternatives else None
    return RouteAnalyzeResponse(
        reachable=found.reachable,
        detail=found.detail,
        hops=best.hops if best else [],
        total_cost=best.total_cost if best else None,
    )


@router.get("/reachable")
def reachable(
    operation_id: uuid.UUID, source_host_id: uuid.UUID, db: Session = Depends(get_db, scope="function")
) -> dict[str, Any]:
    try:
        hosts = Engine.of(db, operation_id).reachable_hosts(str(source_host_id))
    except UnknownPlaceError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    return {"source_host_id": str(source_host_id), "reachable_host_ids": hosts}


@router.get("/alternatives", response_model=RouteAlternativesResponse)
def get_alternative_routes(
    operation_id: uuid.UUID,
    source_host_id: uuid.UUID,
    destination_host_id: uuid.UUID,
    k: int = Query(default=5, ge=1, le=20, description="Max number of alternative paths to return."),
    db: Session = Depends(get_db, scope="function"),
) -> RouteAlternativesResponse:
    """Up to k routes, best first. Two tunnels between the same hosts are two routes.

    A host that is not part of the operation is "not reachable" here, not a 404.
    """
    return _alternatives(db, operation_id, source_host_id, destination_host_id, k)


def _alternatives(
    db: Session, operation_id: uuid.UUID, source: uuid.UUID, target: uuid.UUID, count: int
) -> RouteAlternativesResponse:
    engine = Engine.of(db, operation_id)
    try:
        found = engine.host_routes(str(source), str(target), count)
        detail = None if found else engine.why_not(str(source), str(target))
    except UnknownPlaceError as error:
        found, detail = [], str(error)
    return RouteAlternativesResponse(reachable=bool(found), detail=detail, alternatives=found)


@router.get("/single-points-of-failure", response_model=SinglePointsOfFailureResponse)
def get_single_points_of_failure(
    operation_id: uuid.UUID,
    source_host_id: uuid.UUID,
    destination_host_ids: list[uuid.UUID] = Query(
        default=[], description="Hosts to check reachability of; empty returns a vacuous result."
    ),
    every_host: bool = Query(default=False, description="Check every other host, without listing them."),
    db: Session = Depends(get_db, scope="function"),
) -> SinglePointsOfFailureResponse:
    """Hosts and tunnels that every route to some destination needs.

    An unknown source is a 404: "everything is unreachable" would read as a
    finding about the network.
    """
    try:
        engine, source = Engine.of(db, operation_id), str(source_host_id)
        targets = [h for h in engine.facts.hosts if h != source] if every_host else map(str, destination_host_ids)
        return engine.weak_points(source, list(targets))
    except UnknownPlaceError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
