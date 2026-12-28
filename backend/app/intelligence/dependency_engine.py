"""Dependency-impact analysis over the tunnel-to-tunnel DEPENDS_ON
graph (Section 8: reverse-BFS dependency traversal, answering "what
else breaks if this tunnel fails"). Operates on the graph
app.graph.dependency_graph.build_dependency_graph produces -- a
different graph, with different nodes, from the host-connectivity one
app.intelligence.route_engine and app.intelligence.spof use.
"""
import networkx as nx


def dependency_impact(graph: "nx.DiGraph[str]", tunnel_id: str) -> set[str]:
    """All tunnels, directly or transitively, impacted if `tunnel_id`
    fails -- every tunnel with a DEPENDS_ON path reaching tunnel_id.

    Graph edges run dependent -> depends_on, so "what breaks if
    tunnel_id fails" is exactly nx.ancestors(graph, tunnel_id): every
    node with a directed path *to* tunnel_id. That is the reverse-BFS
    Section 8 calls for -- ancestors in a forward-edge graph is a
    backward traversal by definition, not a separate algorithm.

    A tunnel with no node in the graph (no dependency rows reference it
    either way) returns an empty set rather than raising -- that is the
    normal case for most tunnels, not an error. A cycle in the
    dependency data (confirmed directly: nx.ancestors terminates
    correctly and returns the right finite set even with one present)
    does not need special-casing here, though it would be worth a data-
    integrity check elsewhere eventually.
    """
    if tunnel_id not in graph:
        return set()
    return set(nx.ancestors(graph, tunnel_id))
