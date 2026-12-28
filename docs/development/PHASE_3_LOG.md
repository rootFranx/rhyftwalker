# Phase 3 — Full Route Intelligence (Alternative Paths, Dependency Analysis, Single-Point-of-Failure Detection)

Logged per the nine-step methodology, across the four stages you
approved individually (3.0 through 3.3).

## 1. Objective

Deliver the remaining items from Section 14 of the Phase 0 architecture
review's Phase 3 scope -- alternative paths, dependency analysis,
single-point-of-failure detection -- plus the API surface to reach
them, while first bringing two Phase 2 defects you found during local
verification into the delivered codebase, so it stops diverging from
what actually runs.

## 2. Dependencies

Phase 2's data model, `build_operation_graph`, `shortest_path` /
`reachable_from`, and the 19 tests green at the start of this phase (13
Phase 2 + 6 enum round-trip added in Stage 3.0).

## 3. Implementation decisions

### Stage 3.0 — carry-forward corrections
- Confirmed by grep, not assumption, that all 8 `SAEnum(...)` calls
  needed `values_callable`, not only `OperationStatus`. Centralized
  into one `enum_values_callable` helper in `app/models/base.py`
  rather than repeating the lambda 8 times -- a deliberate
  generalization of the fix's *effect*, flagged to you at the time
  rather than silently diverging from your local diff's literal form.
- `record_event`'s missing flush: root cause confirmed rather than
  patched blind -- both the production and test sessions run with
  `autoflush=False`, and `CRUDRepository.create()` already flushed;
  `record_event` was the one place that didn't.
- Added `test_enum_roundtrip.py` (6 tests, one per enum-bearing table),
  each forcing `session.expire_all()` before re-reading, so it proves
  the actual Postgres round-trip rather than trusting the cached Python
  object.

### Stage 3.1 — pure algorithms
- `alternative_paths`: k-shortest-simple-paths via
  `networkx.shortest_simple_paths`. Discovered, by running it, that
  this function does not support `MultiDiGraph` at all (raises
  `NetworkXNotImplemented`) -- added `_collapse_to_simple_digraph`,
  keeping the cheapest of any parallel tunnels between the same two
  hosts, which is lossless for path-finding (a parallel tunnel is a
  redundancy question, not a different route).
- `single_points_of_failure`: brute-force removal-and-recheck per node
  and edge, per Section 8 (not an approximate articulation-point
  algorithm, since it must respect tunnel state). The source host is
  excluded from candidate removal (trivially fails everything). A
  destination already unreachable at baseline is reported separately
  and excluded from every check. A destination that is also a pivot for
  another destination is still tested, with its own trivial
  self-disconnection excluded from the result.
- `dependency_impact`: `nx.ancestors` over a *separate* dependency
  graph -- confirmed this is exactly the reverse-BFS Section 8 calls
  for, not a distinct algorithm, since `DEPENDS_ON` edges run
  dependent → depends-on.
- New graph builder, `app/graph/dependency_graph.py`, kept entirely
  separate from `app.graph.builder`: `DEPENDS_ON` connects tunnels to
  tunnels, not hosts to hosts.
- Cost model left exactly as Phase 2 built it (hop count × verification
  multiplier) — the explicit decision from Section 3 of the Phase 3
  plan; no placeholder latency field added, to be revisited once
  Phase 6 has real probe data to weight against.

### Stage 3.2 — API and schemas
- `/routes/alternatives` mirrors `/analyze`'s existing style exactly: a
  missing host or no path is `reachable: false` in a `200`, not a
  `404` — consistency within that endpoint family, not the only
  reasonable choice.
- `/routes/single-points-of-failure` deliberately does **not** mirror
  that style: a missing `source_host_id` is a `404` here, because this
  endpoint has no boolean "reachable" to degrade to, and silently
  reporting "everything is unreachable" for a mistyped host ID would
  read as a connectivity finding rather than an invalid parameter.
  `destination_host_ids` is optional (empty default), returning a
  structurally valid, empty-everywhere response instead of a
  validation error.
- `/dependencies/{tunnel_id}/impact` `404`s on a genuinely nonexistent
  tunnel (a real lookup, since the handler needs the tunnel's
  `operation_id` regardless) — stricter than the pre-existing one-hop
  `/dependencies/{tunnel_id}`, which still returns an empty list either
  way and was left unchanged.
- `k` for `/routes/alternatives` bounded to `[1, 20]` at the API layer
  — a safeguard against a pathologically expensive request, not
  specified in the architecture review but a reasonable addition.

### Stage 3.3 — integration tests
- Reused the existing `db_client`/`db_session` fixtures and the
  `_create_operation`/`_create_host`/`_create_tunnel` helper pattern
  already established in `test_operations_hosts_tunnels.py`, redefined
  locally per new test file rather than imported across test modules or
  added to `conftest.py`, to keep the stage purely additive.
- Found `/routes/reachable` had zero prior test coverage despite
  `routes.py` being fully rewritten in Stage 3.2 — closed that gap.
  `/analyze` was not re-tested: it already had dedicated coverage and
  duplicating it wasn't asked for.

## 4. Implementation

**New files, across all four stages:**
`backend/app/graph/dependency_graph.py`;
`backend/app/intelligence/spof.py`;
`backend/app/intelligence/dependency_engine.py`;
`backend/tests/test_enum_roundtrip.py`;
`backend/tests/test_alternative_paths.py`;
`backend/tests/test_single_points_of_failure.py`;
`backend/tests/test_dependency_impact.py`;
`backend/tests/test_route_alternatives_integration.py`;
`backend/tests/test_single_points_of_failure_integration.py`;
`backend/tests/test_dependency_impact_integration.py`;
`backend/tests/test_routes_backward_compatibility.py`;
`docs/architecture/architecture-review.md`;
`docs/api/endpoints.md`;
`docs/development/PHASE_3_LOG.md` (this file).

**Modified files:**
`backend/app/models/{base,operation,host,tunnel,dependency,route,event}.py`
(Stage 3.0); `backend/app/events/bus.py` (Stage 3.0);
`backend/app/intelligence/route_engine.py` (Stage 3.1: `alternative_paths`
plus the bugfix below); `backend/app/graph/__init__.py` and
`backend/app/intelligence/__init__.py` (Stage 3.1 docstrings);
`backend/app/schemas/{route,dependency}.py` and
`backend/app/api/v1/{routes,dependencies}.py` (Stage 3.2); `README.md`
(Stage 3.4).

**New API endpoints** (full detail in `docs/api/endpoints.md`):
`GET /api/v1/routes/alternatives`,
`GET /api/v1/routes/single-points-of-failure`,
`GET /api/v1/dependencies/{tunnel_id}/impact`.

## 5–6. Tests, and what was actually run where

This phase had an unusually sharp split, stated plainly rather than
summarized away: Stage 3.1's three pure algorithms were **actually
executed**, directly, in the sandbox this phase was built in — NetworkX
is installed there; nothing else in the stack is. That execution caught
one real bug (below). Every other stage's tests — the enum round-trip
tests (3.0), the new API/schema wiring (3.2, checked only via an
AST-based import-resolution pass, not execution), and all 19
integration tests (3.3) — were written carefully but could not be
executed in that sandbox, for the same reason as every prior phase: no
network access there, so FastAPI/SQLAlchemy/Postgres were never
installable.

You ran the real suite after every stage:

| Stage | Result you reported | New tests that stage |
|---|---|---|
| 3.0 | 19 passed | +6 (enum round-trip) |
| 3.1 | 36 passed | +17 (7 alt-path, 5 SPOF, 5 dependency-impact unit tests) |
| 3.2 | 36 passed | +0 (API/schemas only) |
| 3.3 | **55 passed, 1 non-blocking warning** | +19 (integration) |

**Final verification result, as you reported it: 55 passed, 1
non-blocking warning.**

**Bug found and fixed during Stage 3.1, by running the code, not by
review:** `networkx.shortest_simple_paths` raises `NetworkXNoPath`
*lazily*, during generator iteration, not when the generator is
created. A first version of `alternative_paths` only wrapped the
creation call in `try/except`, letting the exception escape uncaught on
a genuine "no path" test case. Fixed by moving the `try` to wrap the
iteration too; re-verified immediately after, alongside the full
algorithm suite.

**A second finding, also only catchable by running it:**
`networkx.shortest_simple_paths` does not support `MultiDiGraph` at all
— confirmed directly (`NetworkXNotImplemented`). `build_operation_graph`'s
output had to be collapsed to a simple `DiGraph` before
`alternative_paths` could call it.

**No bugs were found or fixed in Stage 3.2 or Stage 3.3** — not because
that code is necessarily more correct, but because neither stage had
anything executable in the sandbox this work was built in, a
distinction worth being explicit about rather than letting "all green"
reports from every stage read as equally earned.

## 7. Code quality

Unchanged from Phase 1/2: `ruff`/`mypy` remain configured in
`pyproject.toml` but unrun, for the same no-network reason. Every new
Python file passed `python3 -m py_compile`; Stage 3.2's API/schema
files additionally passed an AST-based check confirming every internal
`app.*` import resolves to a name that actually exists — `py_compile`
alone would not catch a typo'd import, since it only checks syntax, not
cross-module name resolution.

## 8. Documentation

This file; `docs/api/endpoints.md` (the full current API reference —
every endpoint from Phase 2 and Phase 3, not just this phase's three
additions, with parameters, response shape, and validation/error
behaviour for each); `docs/architecture/architecture-review.md` (the
Phase 0 review, exported byte-for-byte from its authoritative Claude
Doc source rather than retyped from memory, so the repository is no
longer missing it — nothing was reconstructed or invented to produce
this file); and `README.md`, updated to reflect currently-implemented
capabilities and the 55-test result without overstating anything this
phase did not touch.

## 9. Remaining limitations

Everything named as a limitation in `PHASE_2_LOG.md` still holds except
where this phase explicitly addressed it:

- The two enum/flush defects are fixed (Stage 3.0) and covered by a
  regression test.
- Alternative paths, dependency impact, and SPOF detection now exist
  (this phase). The cost model remains the simplified hop-count ×
  verification-multiplier version, by the explicit decision in Section
  3 of the Phase 3 plan — not revisited until Phase 6 has real probe
  data to weight against.
- **Still not implemented, same as before:** authentication/authorization;
  live Ligolo-ng/Chisel adapters (Phase 5); tunnel health monitoring and
  WebSocket push (Phase 6); the Operation Time Machine (Phase 7);
  What-if Simulation (Phase 8); any topology/route UI on the frontend
  (Phase 4) — the frontend still has only the Phase 2 API-client stub,
  untouched this phase.
- `Route`/`RouteStep` still exist unused; nothing in Phase 3 persists a
  computed route, alternative path, or SPOF result — every one of the
  three new endpoints computes on demand and returns, same as
  `/analyze` already did.
- Both graph builders (`build_operation_graph` and the new
  `build_dependency_graph`) still rebuild fresh on every request —
  correct at current scale (Section 12, Risk 3 of the architecture
  review), not yet benchmarked under load as Section 11 of that review
  recommends. Worth doing before Phase 6 adds a live polling loop that
  will call these builders far more frequently than any test here has.

---

*Phase 3 implementation is complete across Stages 3.0–3.3, locally
verified by you at each stage and finally at 55 passed, 1 non-blocking
warning. This documentation stage (3.4) is itself awaiting your review
before Phase 3 is declared done, per your instruction — nothing below
this line declares it done on its own authority.*
