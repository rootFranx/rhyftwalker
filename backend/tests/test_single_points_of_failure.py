"""Unit tests for single_points_of_failure (Stage 3.1), against
hand-built graphs -- no database involved. Logic verified directly in
the build environment before being committed here."""
import networkx as nx

from app.intelligence.spof import single_points_of_failure


def test_linear_chain_every_node_and_edge_is_a_spof() -> None:
    g = nx.MultiDiGraph()
    g.add_edge("a", "b", tunnel_id="ab", state="connected", cost=1.0)
    g.add_edge("b", "c", tunnel_id="bc", state="connected", cost=1.0)
    g.add_edge("c", "d", tunnel_id="cd", state="connected", cost=1.0)
    result = single_points_of_failure(g, "a", {"d"})
    assert {r["node"] for r in result["single_point_of_failure_nodes"]} == {"b", "c"}
    assert {r["tunnel_id"] for r in result["single_point_of_failure_tunnels"]} == {"ab", "bc", "cd"}
    assert result["already_unreachable_destinations"] == []


def test_redundant_diamond_paths_have_no_spof() -> None:
    g = nx.MultiDiGraph()
    g.add_edge("a", "b", tunnel_id="ab", state="connected", cost=1.0)
    g.add_edge("b", "d", tunnel_id="bd", state="connected", cost=1.0)
    g.add_edge("a", "c", tunnel_id="ac", state="connected", cost=1.0)
    g.add_edge("c", "d", tunnel_id="cd", state="connected", cost=1.0)
    result = single_points_of_failure(g, "a", {"d"})
    assert result["single_point_of_failure_nodes"] == []
    assert result["single_point_of_failure_tunnels"] == []


def test_already_unreachable_destination_is_reported_separately() -> None:
    g = nx.MultiDiGraph()
    g.add_node("isolated")
    g.add_edge("a", "b", tunnel_id="ab", state="connected", cost=1.0)
    result = single_points_of_failure(g, "a", {"isolated", "b"})
    assert result["already_unreachable_destinations"] == ["isolated"]
    affected_everywhere = {
        d for n in result["single_point_of_failure_nodes"] for d in n["affected_destinations"]
    }
    assert "isolated" not in affected_everywhere


def test_redundant_parallel_tunnels_are_not_individually_a_spof() -> None:
    g = nx.MultiDiGraph()
    g.add_edge("a", "b", tunnel_id="t1", state="connected", cost=1.0)
    g.add_edge("a", "b", tunnel_id="t2", state="connected", cost=1.0)
    result = single_points_of_failure(g, "a", {"b"})
    assert result["single_point_of_failure_tunnels"] == []


def test_destination_that_is_also_a_pivot_excludes_itself() -> None:
    g = nx.MultiDiGraph()
    g.add_edge("a", "b", tunnel_id="ab", state="connected", cost=1.0)
    g.add_edge("b", "c", tunnel_id="bc", state="connected", cost=1.0)
    result = single_points_of_failure(g, "a", {"b", "c"})
    node_map = {r["node"]: set(r["affected_destinations"]) for r in result["single_point_of_failure_nodes"]}
    assert node_map.get("b") == {"c"}
