"""Two graph builders, kept separate because they build different
graphs for different purposes (Section 5 of the architecture review):

- app.graph.builder.build_operation_graph: host-connectivity graph
  (Hosts as nodes, Tunnels as edges). Used by route_engine and spof.
- app.graph.dependency_graph.build_dependency_graph: tunnel-to-tunnel
  DEPENDS_ON graph (Tunnels as nodes). Used by dependency_engine.

Per-operation caching and event-driven cache invalidation remain a
later refinement -- both builders rebuild fresh on every call, which is
the correct and simple starting point at the node/edge counts a single
engagement produces (Section 12, Risk 3).
"""
