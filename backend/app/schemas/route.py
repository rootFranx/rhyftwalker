import uuid
from datetime import datetime
from typing import Literal, Optional

from pydantic import BaseModel, Field

from app.routing.policy import Basis, Freshness
from app.schemas.action import Action


class RouteAnalyzeRequest(BaseModel):
    operation_id: uuid.UUID
    source_host_id: uuid.UUID
    destination_host_id: uuid.UUID


class RouteHop(BaseModel):
    """From one host to the next. One made over a shared network has no tunnel."""

    source_host_id: str
    target_host_id: str
    tunnel_id: Optional[str]
    state: Optional[str]
    network_id: Optional[str] = None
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


# --- Explained routes -------------------------------------------------------

#: reachable: every step is recorded and nothing recent speaks against it.
#: uncertain: a step is stale, assumed, or uses a tunnel not known to be up.
#: partial: only part of the network is covered.
#: port_only: nothing but the listed forwarded ports gets there.
Outcome = Literal["reachable", "uncertain", "partial", "port_only", "unreachable"]


class RouteRef(BaseModel):
    type: Literal["host", "network", "interface", "tunnel", "route"]
    id: str


class RoutePlace(BaseModel):
    """A point on a route. `id` is empty for an address nothing is recorded at."""

    type: Literal["host", "network", "address"]
    id: Optional[str]
    name: str


class RouteEvidence(RouteRef):
    """A record a step relies on, and how far that record can be trusted."""

    label: str
    source: str
    basis: Basis
    freshness: Freshness
    as_of: Optional[datetime]


class RouteReason(BaseModel):
    code: str
    message: str
    #: What would settle or fix it, when there is something to do.
    remedy: Optional[str] = None
    refs: list[RouteRef] = []
    #: The ways to carry out the remedy. There is always one when there is a remedy.
    actions: list[Action] = []


class RouteStep(BaseModel):
    kind: Literal["attached", "tunnel", "gateway", "beyond", "delivery", "member"]
    origin: RoutePlace
    to: RoutePlace
    summary: str
    network_id: Optional[str] = None
    tunnel_id: Optional[str] = None
    route_id: Optional[str] = None
    interface_ids: list[str] = []
    #: What the tunnel can carry: routed, proxy, port or unstated.
    capability: Optional[str] = None
    tunnel_state: Optional[str] = None
    basis: Basis
    freshness: Freshness
    as_of: Optional[datetime]
    evidence: list[RouteEvidence]
    restrictions: list[str]
    assumptions: list[str]
    #: Why this step may not hold at the moment.
    doubts: list[str]
    #: What would settle those.
    actions: list[Action] = []
    #: Set on a step that cannot be made. Only in routes that are unavailable.
    blocked: Optional[RouteReason] = None


class ExplainedRoute(BaseModel):
    #: Tells routes apart between requests, as long as they use the same records.
    key: str
    outcome: Outcome
    steps: list[RouteStep]
    #: The weakest of its steps.
    basis: Basis
    freshness: Freshness
    as_of: Optional[datetime]
    #: What can be sent the whole way.
    carries: str
    #: "tcp/443" when only one port gets there.
    port: Optional[str] = None


class Interpretation(BaseModel):
    """One thing the destination can mean, and how to get there."""

    label: str
    host_id: Optional[str] = None
    network_id: Optional[str] = None
    address: Optional[str] = None
    outcome: Outcome
    summary: str
    #: Best first.
    routes: list[ExplainedRoute]
    #: Routes that would exist if one thing were put right.
    unavailable: list[ExplainedRoute]
    #: Why it cannot be reached. Empty when it can.
    reasons: list[RouteReason]


class RouteTrace(BaseModel):
    source: RoutePlace
    destination: str
    port: Optional[int] = None
    protocol: Literal["tcp", "udp"] = "tcp"
    #: More than one record fits the destination, and nothing says which is meant.
    ambiguous: bool
    detail: Optional[str] = None
    interpretations: list[Interpretation]


class ReachItem(BaseModel):
    id: str
    outcome: Outcome
    #: Whether nothing on the best route is in doubt. For a single port, on the
    #: route to that port: every port listed has one.
    certain: bool = False
    basis: Optional[Basis] = None
    freshness: Optional[Freshness] = None
    as_of: Optional[datetime] = None
    #: Tunnels on the best route, in order.
    tunnel_ids: list[str] = Field(default=[])
    #: Forwarded ports that get there, when nothing else does.
    ports: list[str] = Field(default=[])


class RouteReach(BaseModel):
    source: RoutePlace
    hosts: list[ReachItem]
    networks: list[ReachItem]
