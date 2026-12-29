"""dependency_impact against hand-built dependency graphs, a cycle included.
No database involved."""
import networkx as nx

from app.intelligence.dependency_engine import dependency_impact


def test_simple_chain_transitive_impact() -> None:
    g = nx.DiGraph()
    g.add_edge("A", "B")
    g.add_edge("B", "C")
    assert dependency_impact(g, "C") == {"A", "B"}
    assert dependency_impact(g, "B") == {"A"}
    assert dependency_impact(g, "A") == set()


def test_isolated_tunnel_returns_empty_set() -> None:
    g = nx.DiGraph()
    g.add_node("X")
    assert dependency_impact(g, "X") == set()


def test_absent_tunnel_returns_empty_set_not_an_error() -> None:
    g = nx.DiGraph()
    g.add_node("X")
    assert dependency_impact(g, "not-a-real-tunnel") == set()


def test_cycle_is_handled_without_error() -> None:
    g = nx.DiGraph()
    g.add_edge("A", "B")
    g.add_edge("B", "A")
    assert dependency_impact(g, "A") == {"B"}
    assert dependency_impact(g, "B") == {"A"}


def test_diamond_dependency_finds_all_transitive_dependents() -> None:
    g = nx.DiGraph()
    g.add_edge("B", "A")
    g.add_edge("C", "A")
    g.add_edge("D", "B")
    g.add_edge("D", "C")
    assert dependency_impact(g, "A") == {"B", "C", "D"}
