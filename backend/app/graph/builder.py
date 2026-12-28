"""Builds the in-memory NetworkX graph for one Operation from the
relational store. Per Section 5 of the architecture review: Postgres is
the source of truth, this graph is rebuilt on demand and never written
back to.
"""
import uuid

import networkx as nx
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.host import Host
from app.models.provenance import ReviewStatus
from app.models.tunnel import Tunnel, TunnelState

# Cost multipliers per Section 8 / Section 16 (simplified cost model: hop
# count x verification multiplier only -- no latency input yet, since
# there is no probing data to weight it against until Phase 6).
_STATE_COST_MULTIPLIER: dict[TunnelState, float] = {
    TunnelState.CONNECTED: 1.0,
    TunnelState.REACHABLE: 1.5,
    TunnelState.UNKNOWN: 4.0,
}


def build_operation_graph(
    session: Session, operation_id: uuid.UUID, *, include_disconnected: bool = False
) -> "nx.MultiDiGraph[str]":
    """Build a directed multigraph of Hosts connected by Tunnels.

    Nodes are Host ids (as strings). Each Tunnel with a target host
    becomes one directed edge from its source host to its target host,
    carrying the tunnels id, state and cost. A Tunnel with no
    target_host_id (a bare listener) contributes no edge -- an edge
    needs two endpoints to reason about a route across it. A
    DISCONNECTED tunnel is excluded unless include_disconnected is set
    (used for "what paths existed historically" style queries, Section 8).
    """
    graph: "nx.MultiDiGraph[str]" = nx.MultiDiGraph()

    hosts = session.scalars(
        select(Host).where(
            Host.operation_id == operation_id, Host.review_status != ReviewStatus.REJECTED
        )
    ).all()
    for host in hosts:
        graph.add_node(str(host.id), hostname=host.hostname, role=host.primary_role.value)

    tunnels = session.scalars(
        select(Tunnel).where(
            Tunnel.operation_id == operation_id, Tunnel.review_status != ReviewStatus.REJECTED
        )
    ).all()
    for tunnel in tunnels:
        if tunnel.target_host_id is None:
            continue
        # add_edge would otherwise create a node for another operation's host.
        if str(tunnel.source_host_id) not in graph or str(tunnel.target_host_id) not in graph:
            continue
        if tunnel.state == TunnelState.DISCONNECTED and not include_disconnected:
            continue
        cost = _STATE_COST_MULTIPLIER.get(tunnel.state, 4.0) if tunnel.state != TunnelState.DISCONNECTED else 4.0
        graph.add_edge(
            str(tunnel.source_host_id),
            str(tunnel.target_host_id),
            key=str(tunnel.id),
            tunnel_id=str(tunnel.id),
            state=tunnel.state.value,
            cost=cost,
        )

    return graph
