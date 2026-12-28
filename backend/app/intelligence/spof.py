"""Single-point-of-failure detection over the host-connectivity graph
(Section 8 of the architecture review).

Brute-force removal-and-reachability-recheck, deliberately not an
approximate articulation-point algorithm: an articulation point in the
graph-theory sense does not know about tunnel *state*, and a tunnel
that is already DISCONNECTED is excluded from the graph before this
module ever sees it (see app.graph.builder). Brute force is O(V*(V+E))
for nodes and O(E*(V+E)) for edges -- fine at the node/edge counts one
engagement produces (Section 12, Risk 3), and correct regardless of
graph shape, which an approximate shortcut would not guarantee here.
"""
from typing import Any

import networkx as nx

from app.intelligence.route_engine import NoPathError, reachable_from


def single_points_of_failure(
    graph: "nx.MultiDiGraph[str]", source: str, destinations: set[str]
) -> dict[str, Any]:
    """For each node and each edge in the graph (except the source
    itself, whose own removal trivially disconnects everything and is
    not an interesting finding), remove it from a working copy and
    check which of `destinations` -- restricted to ones currently
    reachable from source -- become unreachable as a result.

    A destination already unreachable at baseline is reported
    separately (nothing can be a "single point of failure" for a
    destination that was never reachable to begin with) and excluded
    from every node/edge check. A node that is itself one of the
    destinations is still tested (it may be a pivot for *other*
    destinations too), but its own trivial self-disconnection is never
    counted as an affected destination.

    Returns:
        {
            "source_host_id": str,
            "already_unreachable_destinations": sorted list[str],
            "single_point_of_failure_nodes": [
                {"node": str, "affected_destinations": sorted list[str]}
            ],
            "single_point_of_failure_tunnels": [
                {"tunnel_id": str, "source_host_id": str,
                 "target_host_id": str, "affected_destinations": sorted list[str]}
            ],
        }
    """
    if source not in graph:
        raise NoPathError(f"{source} not present in this operations graph")

    destinations = set(destinations)
    baseline_reachable = reachable_from(graph, source)
    already_unreachable = destinations - baseline_reachable
    reachable_destinations = destinations & baseline_reachable

    node_results = []
    if reachable_destinations:
        for node in list(graph.nodes()):
            if node == source:
                continue
            working = graph.copy()
            working.remove_node(node)
            reachable_after = reachable_from(working, source)
            affected = {d for d in reachable_destinations if d != node and d not in reachable_after}
            if affected:
                node_results.append({"node": node, "affected_destinations": sorted(affected)})

    edge_results = []
    if reachable_destinations:
        for u, v, key, data in list(graph.edges(keys=True, data=True)):
            working = graph.copy()
            working.remove_edge(u, v, key)
            reachable_after = reachable_from(working, source)
            affected = {d for d in reachable_destinations if d not in reachable_after}
            if affected:
                edge_results.append(
                    {
                        "tunnel_id": data["tunnel_id"],
                        "source_host_id": u,
                        "target_host_id": v,
                        "affected_destinations": sorted(affected),
                    }
                )

    return {
        "source_host_id": source,
        "already_unreachable_destinations": sorted(already_unreachable),
        "single_point_of_failure_nodes": node_results,
        "single_point_of_failure_tunnels": edge_results,
    }
