"""Unit tests for alternative_paths (Stage 3.1), against hand-built
graphs -- no database involved. Logic verified directly in the build
environment before being committed here, including the lazy-exception
bug (NetworkXNoPath raised during generator iteration, not at creation)
this testing caught and fixed; see docs/development/PHASE_3_LOG.md.
"""
import networkx as nx
import pytest

from app.intelligence.route_engine import NoPathError, alternative_paths


def test_single_path_returns_one_result() -> None:
    g = nx.MultiDiGraph()
    g.add_edge("a", "b", tunnel_id="t1", state="connected", cost=1.0)
    g.add_edge("b", "c", tunnel_id="t2", state="connected", cost=1.0)
    result = alternative_paths(g, "a", "c", k=5)
    assert len(result) == 1
    assert result[0]["nodes"] == ["a", "b", "c"]
    assert result[0]["total_cost"] == pytest.approx(2.0)


def test_diamond_graph_returns_both_paths_ordered_by_cost() -> None:
    g = nx.MultiDiGraph()
    g.add_edge("a", "b", tunnel_id="ab", state="connected", cost=1.0)
    g.add_edge("b", "d", tunnel_id="bd", state="connected", cost=1.0)
    g.add_edge("a", "c", tunnel_id="ac", state="unknown", cost=4.0)
    g.add_edge("c", "d", tunnel_id="cd", state="connected", cost=1.0)
    result = alternative_paths(g, "a", "d", k=5)
    assert len(result) == 2
    assert result[0]["nodes"] == ["a", "b", "d"]
    assert result[0]["total_cost"] == pytest.approx(2.0)
    assert result[1]["nodes"] == ["a", "c", "d"]
    assert result[1]["total_cost"] == pytest.approx(5.0)


def test_parallel_edges_are_collapsed_not_counted_as_distinct_paths() -> None:
    g = nx.MultiDiGraph()
    g.add_edge("a", "b", tunnel_id="cheap", state="connected", cost=1.0)
    g.add_edge("a", "b", tunnel_id="expensive", state="unknown", cost=4.0)
    g.add_edge("b", "c", tunnel_id="bc", state="connected", cost=1.0)
    result = alternative_paths(g, "a", "c", k=5)
    assert len(result) == 1
    assert result[0]["hops"][0]["tunnel_id"] == "cheap"


def test_k_caps_the_number_of_results() -> None:
    g = nx.MultiDiGraph()
    g.add_edge("a", "b", tunnel_id="ab", state="connected", cost=1.0)
    g.add_edge("b", "d", tunnel_id="bd", state="connected", cost=1.0)
    g.add_edge("a", "c", tunnel_id="ac", state="unknown", cost=4.0)
    g.add_edge("c", "d", tunnel_id="cd", state="connected", cost=1.0)
    result = alternative_paths(g, "a", "d", k=1)
    assert len(result) == 1
    assert result[0]["nodes"] == ["a", "b", "d"]


def test_no_path_raises() -> None:
    g = nx.MultiDiGraph()
    g.add_node("isolated")
    g.add_edge("a", "b", tunnel_id="t1", state="connected", cost=1.0)
    with pytest.raises(NoPathError):
        alternative_paths(g, "a", "isolated", k=5)


def test_source_equals_destination_yields_trivial_result() -> None:
    g = nx.MultiDiGraph()
    g.add_edge("a", "b", tunnel_id="t1", state="connected", cost=1.0)
    result = alternative_paths(g, "a", "a", k=5)
    assert len(result) == 1
    assert result[0]["nodes"] == ["a"]
    assert result[0]["hops"] == []
    assert result[0]["total_cost"] == pytest.approx(0.0)


def test_unknown_node_raises() -> None:
    g = nx.MultiDiGraph()
    g.add_edge("a", "b", tunnel_id="t1", state="connected", cost=1.0)
    with pytest.raises(NoPathError):
        alternative_paths(g, "a", "does-not-exist", k=5)
