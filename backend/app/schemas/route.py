import uuid
from typing import Optional

from pydantic import BaseModel


class RouteAnalyzeRequest(BaseModel):
    operation_id: uuid.UUID
    source_host_id: uuid.UUID
    destination_host_id: uuid.UUID


class RouteHop(BaseModel):
    source_host_id: str
    target_host_id: str
    tunnel_id: str
    state: str
    cost: float


class RouteAnalyzeResponse(BaseModel):
    reachable: bool
    detail: Optional[str] = None
    hops: list[RouteHop]
    total_cost: Optional[float] = None


class RouteAlternative(BaseModel):
    nodes: list[str]
    hops: list[RouteHop]
    total_cost: float


class RouteAlternativesResponse(BaseModel):
    reachable: bool
    detail: Optional[str] = None
    alternatives: list[RouteAlternative]


class SpofHostResult(BaseModel):
    host_id: str
    affected_destination_host_ids: list[str]


class SpofTunnelResult(BaseModel):
    tunnel_id: str
    source_host_id: str
    target_host_id: str
    affected_destination_host_ids: list[str]


class SinglePointsOfFailureResponse(BaseModel):
    source_host_id: str
    already_unreachable_destination_host_ids: list[str]
    single_point_of_failure_hosts: list[SpofHostResult]
    single_point_of_failure_tunnels: list[SpofTunnelResult]
