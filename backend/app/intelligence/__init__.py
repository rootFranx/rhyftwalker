"""Route and dependency intelligence, split across three modules by
which graph they operate on:

- route_engine: shortest_path, alternative_paths, reachable_from --
  all over the host-connectivity graph (app.graph.builder).
- spof: single_points_of_failure -- also over the host-connectivity
  graph, kept separate since it is conceptually distinct from
  path-finding.
- dependency_engine: dependency_impact -- over the separate
  tunnel-to-tunnel dependency graph (app.graph.dependency_graph).

Phase 2 delivered shortest_path and reachable_from. Stage 3.1 of Phase 3
added the other three (Section 8 of the architecture review).
"""
