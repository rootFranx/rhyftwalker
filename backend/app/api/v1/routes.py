"""Route intelligence. Phase 2 delivered shortest path and reachability.
Stage 3.2 of Phase 3 adds alternative paths and single-point-of-failure
detection, wiring Stage 3.1's pure algorithms to the same
build_operation_graph Phase 2 already established -- that function is
unchanged."""
import uuid
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.graph.builder import build_operation_graph
from app.intelligence.route_engine import NoPathError, alternative_paths, reachable_from, shortest_path
from app.intelligence.spof import single_points_of_failure
from app.schemas.route import (
    RouteAlternative,
    RouteAlternativesResponse,
    RouteAnalyzeRequest,
    RouteAnalyzeResponse,
    SinglePointsOfFailureResponse,
    SpofHostResult,
    SpofTunnelResult,
)

router = APIRouter(prefix="/routes", tags=["routes"])


@router.post("/analyze", response_model=RouteAnalyzeResponse)
def analyze_route(payload: RouteAnalyzeRequest, db: Session = Depends(get_db, scope="function")) -> RouteAnalyzeResponse:
    graph = build_operation_graph(db, payload.operation_id)
    try:
        result = shortest_path(graph, str(payload.source_host_id), str(payload.destination_host_id))
    except NoPathError as exc:
        return RouteAnalyzeResponse(reachable=False, detail=str(exc), hops=[], total_cost=None)
    return RouteAnalyzeResponse(
        reachable=True, detail=None, hops=result["hops"], total_cost=result["total_cost"]
    )


@router.get("/reachable")
def reachable(
    operation_id: uuid.UUID, source_host_id: uuid.UUID, db: Session = Depends(get_db, scope="function")
) -> dict[str, Any]:
    graph = build_operation_graph(db, operation_id)
    try:
        hosts = reachable_from(graph, str(source_host_id))
    except NoPathError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return {"source_host_id": str(source_host_id), "reachable_host_ids": sorted(hosts)}


@router.get("/alternatives", response_model=RouteAlternativesResponse)
def get_alternative_routes(
    operation_id: uuid.UUID,
    source_host_id: uuid.UUID,
    destination_host_id: uuid.UUID,
    k: int = Query(default=5, ge=1, le=20, description="Max number of alternative paths to return."),
    db: Session = Depends(get_db, scope="function"),
) -> RouteAlternativesResponse:
    """Up to k simple paths, ordered by increasing cost.

    Deliberately mirrors /analyze's error handling, not /reachable's:
    a source or destination absent from this operation's graph, or no
    path between them, is a meaningful "not reachable" finding for a
    route-analysis endpoint -- returned as reachable=false in a 200, the
    same as /analyze already does -- not a 404. k is bounded to [1, 20]
    to guard against a pathologically expensive request; Section 8's
    default of 5 is unchanged.
    """
    graph = build_operation_graph(db, operation_id)
    try:
        results = alternative_paths(graph, str(source_host_id), str(destination_host_id), k=k)
    except NoPathError as exc:
        return RouteAlternativesResponse(reachable=False, detail=str(exc), alternatives=[])
    return RouteAlternativesResponse(
        reachable=True,
        detail=None,
        alternatives=[
            RouteAlternative(nodes=r["nodes"], hops=r["hops"], total_cost=r["total_cost"])
            for r in results
        ],
    )


@router.get("/single-points-of-failure", response_model=SinglePointsOfFailureResponse)
def get_single_points_of_failure(
    operation_id: uuid.UUID,
    source_host_id: uuid.UUID,
    destination_host_ids: list[uuid.UUID] = Query(
        default=[], description="Hosts to check reachability of; empty returns a vacuous result."
    ),
    db: Session = Depends(get_db, scope="function"),
) -> SinglePointsOfFailureResponse:
    """Unlike /analyze and /alternatives, a source absent from this
    operation's graph is a 404 here, not a reachable=false-style
    response: this endpoint has no single boolean "reachable" outcome
    to fall back on, and silently returning "every destination is
    already unreachable" would read as a connectivity finding rather
    than what it actually is -- an invalid source_host_id. An empty or
    omitted destination_host_ids list is accepted and returns a
    structurally valid, empty-everything response rather than a
    validation error, since "find SPOFs for zero destinations" is a
    meaningful (if vacuous) question, not a malformed one.
    """
    graph = build_operation_graph(db, operation_id)
    try:
        result = single_points_of_failure(
            graph, str(source_host_id), {str(d) for d in destination_host_ids}
        )
    except NoPathError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return SinglePointsOfFailureResponse(
        source_host_id=result["source_host_id"],
        already_unreachable_destination_host_ids=result["already_unreachable_destinations"],
        single_point_of_failure_hosts=[
            SpofHostResult(host_id=n["node"], affected_destination_host_ids=n["affected_destinations"])
            for n in result["single_point_of_failure_nodes"]
        ],
        single_point_of_failure_tunnels=[
            SpofTunnelResult(
                tunnel_id=t["tunnel_id"],
                source_host_id=t["source_host_id"],
                target_host_id=t["target_host_id"],
                affected_destination_host_ids=t["affected_destinations"],
            )
            for t in result["single_point_of_failure_tunnels"]
        ],
    )
