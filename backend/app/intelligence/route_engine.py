"""Host-connectivity route intelligence.

Phase 2 scope was shortest path and reachability only. Stage 3.1 of
Phase 3 adds alternative_paths (Section 8: k-shortest-simple-paths).
Dependency traversal and single-point-of-failure detection live in
their own modules (app.intelligence.dependency_engine,
app.intelligence.spof) -- SPOF operates on this same host-connectivity
graph, but is conceptually distinct enough from path-finding to warrant
its own file; dependency traversal operates on an entirely different
graph (tunnel-to-tunnel, built by app.graph.dependency_graph) and does
not belong here at all.
"""
import itertools

from typing import Any

import networkx as nx


class NoPathError(Exception):
    pass


def shortest_path(graph: "nx.MultiDiGraph[str]", source: str, destination: str) -> dict[str, Any]:
    """Dijkstra shortest path by cost. Raises NoPathError if either node
    is absent from the graph or no path connects them."""
    if source not in graph or destination not in graph:
        raise NoPathError(f"{source} or {destination} not present in this operations graph")
    try:
        path_nodes = nx.dijkstra_path(graph, source, destination, weight="cost")
        total_cost = nx.dijkstra_path_length(graph, source, destination, weight="cost")
    except nx.NetworkXNoPath as exc:
        raise NoPathError(f"No path from {source} to {destination}") from exc

    hops = []
    for u, v in zip(path_nodes[:-1], path_nodes[1:]):
        # MultiDiGraph: several parallel tunnels can connect the same pair;
        # pick the lowest-cost one for the reported hop.
        edge_data = min(graph.get_edge_data(u, v).values(), key=lambda d: d["cost"])
        hops.append(
            {
                "source_host_id": u,
                "target_host_id": v,
                "tunnel_id": edge_data["tunnel_id"],
                "state": edge_data["state"],
                "cost": edge_data["cost"],
            }
        )

    return {"nodes": path_nodes, "hops": hops, "total_cost": total_cost}


def reachable_from(graph: "nx.MultiDiGraph[str]", source: str) -> set[str]:
    """All hosts reachable from source via directed, cost-weighted edges
    (an edge only exists in the graph if its tunnel is not DISCONNECTED;
    see app.graph.builder)."""
    if source not in graph:
        raise NoPathError(f"{source} not present in this operations graph")
    return set(nx.descendants(graph, source)) | {source}


def _collapse_to_simple_digraph(graph: "nx.MultiDiGraph[str]") -> "nx.DiGraph[str]":
    """nx.shortest_simple_paths does not support MultiDiGraph -- confirmed
    directly (it raises NetworkXNotImplemented), unlike nx.dijkstra_path
    above, which handles parallel edges natively. Collapse to a simple
    DiGraph by keeping only the lowest-cost parallel edge between each
    ordered pair of nodes -- the same choice shortest_path makes above
    when picking which tunnel to report for a hop.

    This is lossless for alternative-path purposes: alternative paths
    are about distinct routes through different pivots (different node
    sequences), not about offering multiple tunnels between the same
    two hosts, so collapsing to the cheapest parallel edge per pair
    never hides a genuinely different route.
    """
    simple: "nx.DiGraph[str]" = nx.DiGraph()
    simple.add_nodes_from(graph.nodes(data=True))
    for u, v, data in graph.edges(data=True):
        if not simple.has_edge(u, v) or data["cost"] < simple[u][v]["cost"]:
            simple.add_edge(u, v, **data)
    return simple


def alternative_paths(
    graph: "nx.MultiDiGraph[str]", source: str, destination: str, k: int = 5
) -> list[dict[str, Any]]:
    """Up to k distinct simple paths from source to destination, ordered
    by increasing total cost (Section 8: k-shortest-simple-paths,
    default k=5, capped to avoid combinatorial blow-up on dense graphs).
    Each result has the same shape as shortest_path's return value.

    Edge cases, confirmed directly rather than assumed: if source
    equals destination, yields one trivial zero-hop, zero-cost result.
    If fewer than k simple paths exist, returns however many do -- "up
    to k", not exactly k. If k is 0 or negative, returns an empty list.
    """
    if source not in graph or destination not in graph:
        raise NoPathError(f"{source} or {destination} not present in this operations graph")

    simple_graph = _collapse_to_simple_digraph(graph)
    results = []
    try:
        # nx.shortest_simple_paths returns a generator; it raises
        # NetworkXNoPath lazily, the first time the generator is actually
        # advanced -- not when it's created. Confirmed directly (an
        # earlier version of this function that only wrapped the call to
        # shortest_simple_paths, not the loop below, let the exception
        # escape uncaught). The try block has to cover the iteration too.
        paths_iter = nx.shortest_simple_paths(simple_graph, source, destination, weight="cost")
        for path_nodes in itertools.islice(paths_iter, max(k, 0)):
            hops = []
            total_cost = 0.0
            for u, v in zip(path_nodes[:-1], path_nodes[1:]):
                edge_data = simple_graph[u][v]
                hops.append(
                    {
                        "source_host_id": u,
                        "target_host_id": v,
                        "tunnel_id": edge_data["tunnel_id"],
                        "state": edge_data["state"],
                        "cost": edge_data["cost"],
                    }
                )
                total_cost += edge_data["cost"]
            results.append({"nodes": path_nodes, "hops": hops, "total_cost": total_cost})
    except nx.NetworkXNoPath as exc:
        raise NoPathError(f"No path from {source} to {destination}") from exc
    return results
