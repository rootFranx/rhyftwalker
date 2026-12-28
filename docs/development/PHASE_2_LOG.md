# Phase 2 — Database Models, Migrations, CRUD API, Minimal Graph Engine

Logged per the nine-step methodology, against the MVP scope and the four
decisions you approved after the Phase 0 review.

## 1. Objective
Deliver the real data model, the first Alembic migration, CRUD
endpoints, and a minimal NetworkX graph engine (shortest path +
reachability only, per the approved reordering that folded this into
Phase 2 rather than Phase 3).

## 2. Dependencies
Phase 1 scaffold (FastAPI app factory, Alembic wiring, pytest harness,
Docker Compose). Verified working on your machine before this phase
began.

## 3. Implementation decisions
- **Entities built:** Operation, Host, NetworkInterface, Network,
  Tunnel, Dependency, Route/RouteStep, Event -- the subset the approved
  MVP (topology model, graph relationships, basic route intelligence,
  manual ingestion, simulated adapter) actually needs.
- **Entities deliberately deferred, not forgotten:** `Listener` is
  folded into `Tunnel` as `listener_port`/`listener_protocol` fields
  (Section 16 simplification -- split it out later only if a listener
  with no associated tunnel actually comes up). `ConnectivityProbe` is
  deferred to Phase 6: nothing in Phase 2 runs live verification, so the
  table would sit empty; `Tunnel.state` plus the deterministic
  state-report endpoint already carry the DECLARED/VERIFIED distinction
  for now.
- **Event.id is a BigInteger autoincrement, not a UUID** -- the one
  deliberate deviation from "every entity is UUID-keyed." Event is a
  sequence by nature; a monotonic integer *is* the "event identity" your
  decision 3 asks for, alongside `occurred_at` (source timestamp) and
  `ingested_at` (ingestion timestamp).
- **Deterministic event handling (your decision 3), implemented
  concretely:** `app/services/tunnel_state_service.py` row-locks the
  target tunnel, compares the incoming report's `occurred_at` against
  `Tunnel.state_updated_at`, and only applies the report if it is not
  older. A stale report is **never silently dropped** -- it is still
  appended to the Event log with `applied: false` and a reason, so it
  stays visible for investigation via `GET /api/v1/events`. Covered by
  `test_stale_state_report_is_not_applied`.
- **PostgreSQL from day one** (your decision 4): no SQLite fallback
  anywhere in the code or Compose file.
- **Chisel/undocumented tools:** nothing in Phase 2 talks to Chisel or
  Ligolo-ng at all yet (that is Phase 5); this decision applies when
  those adapters are built and is recorded here so it is not forgotten
  by then.
- **Windows port mapping preserved:** `infrastructure/docker/docker-compose.yml`
  now publishes the backend on host port **18080** (container still
  listens on 8000 internally) -- do not revert this to 8000:8000.
  `app/core/config.py` gained a `cors_origins` setting (default:
  `http://localhost:4173`, `http://localhost:5173`) and `main.py` now
  adds `CORSMiddleware`, so the frontend can call the backend regardless
  of which host port the backend is published on. The frontend gained
  `.env.example` (`VITE_API_BASE_URL=http://localhost:18080`) and
  `src/services/apiClient.ts` reading it -- wiring for Phase 4's actual
  UI calls, not used by anything yet.

## 4. Implementation
Done -- see `app/models/`, `app/schemas/`, `app/repositories/`,
`app/services/tunnel_state_service.py`, `app/graph/builder.py`,
`app/intelligence/route_engine.py`, `app/api/v1/{operations,hosts,
tunnels,dependencies,routes,events}.py`, and
`alembic/versions/0001_initial_schema.py`.

Endpoints delivered (full list in the architecture review, Section 7;
Phase 2 implements all of it except the WebSocket, which is Phase 6):
`POST/GET /operations`, `GET /operations/{id}`, `POST/GET /hosts`,
`GET /hosts/{id}`, `POST/GET /tunnels`, `PATCH /tunnels/{id}/state`,
`POST /dependencies`, `GET /dependencies/{tunnel_id}`,
`POST /routes/analyze`, `GET /routes/reachable`, `GET /events`.

## 5–6. Tests, and what was actually run where
**Run for real, in this sandbox** (Python 3.12 + NetworkX are
installed, no network/Docker): the full route-intelligence logic in
`app/intelligence/route_engine.py` was executed directly against six
hand-built graphs -- a simple chain, parallel edges where the
lower-cost/verified one must win, a disconnected component, an unknown
node, plain reachability, and a reachability cycle. All six passed
before `tests/test_route_intelligence.py` was written to match. This
also caught one real bug during writing (an invalid escaped-quote
f-string in a test file) via `python3 -m py_compile` -- fixed before
delivery, not left for you to find.

**Written but not executable here, same limitation as Phase 1:**
`tests/test_operations_hosts_tunnels.py` (6 integration tests covering
operation/host/tunnel CRUD, the stale-report rule end-to-end, and
`/routes/analyze` over real DB-backed data) needs FastAPI, SQLAlchemy
and a live Postgres -- none of which exist in this sandbox. Every `.py`
file in the repository was verified with `python3 -m py_compile`
(syntax only) before being delivered.

**What still needs to run on your machine, where Phase 1 was verified:**
```
docker compose exec backend alembic upgrade head
docker compose exec backend pytest
```
If `pytest` fails on anything beyond what's described here, that is new
information this sandbox could not have caught -- tell me the failure
and I will fix it directly, rather than guessing.

## 7. Code quality
`ruff`/`mypy --strict` remain configured but unrun, for the same
no-network reason as Phase 1. Flagged, not silently skipped.

## 8. Documentation
This file, inline docstrings on every new module explaining its Phase 2
scope and what is deliberately deferred, and the migration's own
docstring explaining it is hand-authored and needs verification.

## 9. Remaining limitations
- The Alembic migration is **hand-authored**, not autogenerated, because
  Alembic could not run here. Verify it matches the models with
  `docker compose exec backend alembic check` (Alembic ≥1.13) or a fresh
  `alembic revision --autogenerate` diff before building Phase 3 on top
  of it.
- `app/graph/builder.py` rebuilds the graph from scratch on every
  request -- correct and simple at engagement-scale graphs (Section 12,
  Risk 3), but not yet cached; caching is a Phase 3 refinement once
  there's a real reason to add it.
- Alternative paths, dependency-chain traversal and single-point-of-
  failure detection are **not** in this phase -- `app/intelligence/`
  only has `shortest_path` and `reachable_from`, as agreed.
- No auth/authorization exists yet. This was not in your Phase 2
  priority list, and nothing in Phase 2 performs a live network action
  (no ConnectivityProbe yet), so the absence is lower-risk for now than
  it will be once Phase 6 adds live verification -- flagging it here so
  it is not forgotten rather than silently deferred.
- The Starlette deprecation warning mentioned in your message could not
  be addressed: this sandbox cannot reproduce it (FastAPI/Starlette
  aren't installed, no network to install them), and guessing at a fix
  without the actual warning text risks changing the wrong thing. Paste
  the exact warning text and I will fix it precisely.
