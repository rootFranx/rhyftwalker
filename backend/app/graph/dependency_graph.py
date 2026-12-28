"""Builds the tunnel-to-tunnel DEPENDS_ON graph for one operation.

Deliberately separate from app.graph.builder: DEPENDS_ON edges connect
Tunnels to Tunnels (Section 5 of the architecture review), not Hosts to
Hosts, so this is a different graph entirely from the host-connectivity
one build_operation_graph produces, with different nodes and a
different meaning. Nothing in app.graph.builder changes.
"""
import uuid

import networkx as nx
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.dependency import Dependency
from app.models.tunnel import Tunnel


def build_dependency_graph(session: Session, operation_id: uuid.UUID) -> "nx.DiGraph[str]":
    """Nodes are Tunnel ids (as strings), one per tunnel in the
    operation -- including tunnels with no recorded dependencies either
    way, so a lookup against an isolated tunnel finds an empty node
    rather than a missing one. An edge dependent -> depends_on means
    "the dependent tunnel is affected if the depends_on tunnel fails";
    app.intelligence.dependency_engine.dependency_impact walks this
    graph backwards (ancestors of a failing tunnel) to answer "what
    else breaks."
    """
    graph: "nx.DiGraph[str]" = nx.DiGraph()

    tunnel_ids = (
        session.execute(select(Tunnel.id).where(Tunnel.operation_id == operation_id))
        .scalars()
        .all()
    )
    for tunnel_id in tunnel_ids:
        graph.add_node(str(tunnel_id))

    dependencies = (
        session.execute(
            select(Dependency)
            .join(Tunnel, Dependency.dependent_tunnel_id == Tunnel.id)
            .where(Tunnel.operation_id == operation_id)
        )
        .scalars()
        .all()
    )
    for dependency in dependencies:
        if str(dependency.depends_on_tunnel_id) not in graph:
            continue  # belongs to another operation
        graph.add_edge(
            str(dependency.dependent_tunnel_id),
            str(dependency.depends_on_tunnel_id),
            dependency_id=str(dependency.id),
            dependency_type=dependency.dependency_type.value,
        )

    return graph
