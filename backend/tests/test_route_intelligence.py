"""Unit tests for the Phase 2 route engine, against hand-built graphs.

No database involved -- these exercise app.intelligence.route_engine
directly, including the pathological cases Section 11 of the
architecture review calls for (disconnected components, parallel
edges, an unknown node). The underlying assertions here were verified
by hand in the build environment before being committed; see
docs/development/PHASE_2_LOG.md.
"""
import networkx as nx
import pytest

from app.intelligence.route_engine import NoPathError, reachable_from, shortest_path


def _linear_graph() -> nx.MultiDiGraph:
    g = nx.MultiDiGraph()
    g.add_edge("a", "b", tunnel_id="t1", state="connected", cost=1.0)
    g.add_edge("b", "c", tunnel_id="t2", state="reachable", cost=1.5)
    return g


def test_shortest_path_simple_chain() -> None:
    result = shortest_path(_linear_graph(), "a", "c")
    assert result["nodes"] == ["a", "b", "c"]
    assert result["total_cost"] == pytest.approx(2.5)
    assert result["hops"][0]["tunnel_id"] == "t1"
    assert result["hops"][1]["tunnel_id"] == "t2"


def test_shortest_path_prefers_lower_cost_parallel_edge() -> None:
    g = nx.MultiDiGraph()
    g.add_edge("a", "b", tunnel_id="declared", state="unknown", cost=4.0)
    g.add_edge("a", "b", tunnel_id="verified", state="connected", cost=1.0)
    result = shortest_path(g, "a", "b")
    assert result["hops"][0]["tunnel_id"] == "verified"
    assert result["total_cost"] == pytest.approx(1.0)


def test_no_path_in_disconnected_graph() -> None:
    g = nx.MultiDiGraph()
    g.add_node("isolated")
    g.add_edge("a", "b", tunnel_id="t1", state="connected", cost=1.0)
    with pytest.raises(NoPathError):
        shortest_path(g, "a", "isolated")


def test_unknown_node_raises() -> None:
    with pytest.raises(NoPathError):
        shortest_path(_linear_graph(), "a", "does-not-exist")


def test_reachable_from_follows_directed_edges_only() -> None:
    g = _linear_graph()
    assert reachable_from(g, "a") == {"a", "b", "c"}
    assert reachable_from(g, "c") == {"c"}


def test_reachable_from_handles_cycle() -> None:
    g = nx.MultiDiGraph()
    g.add_edge("a", "b", tunnel_id="t1", state="connected", cost=1.0)
    g.add_edge("b", "a", tunnel_id="t2", state="connected", cost=1.0)
    assert reachable_from(g, "a") == {"a", "b"}
