# RHYFTWALKER — Phase 0 Architecture Review

*Prepared per the master vision document. This is architecture only — no implementation code is included, and nothing here should be read as a first cut at Phase 1. It is structured as the thirteen deliverables you asked for, plus the competitive assessment and MVP call at the end.*

## 1. Executive Summary

RHYFTWALKER is a pivot-infrastructure intelligence layer, not a tunneling tool and not a C2 framework. It does not create tunnels, run exploits, or touch target hosts directly — it ingests state from things an operator already runs (manual notes, Ligolo-ng, Chisel) and turns that into a single evidence-graded model of what pivots exist, what depends on what, what is *proven* versus merely *declared*, and what breaks if a piece of that infrastructure disappears.

The real intellectual property here is not NetworkX or Cytoscape — it is the domain vocabulary (CONNECTED / REACHABLE / UNKNOWN / DISCONNECTED; theoretical vs. declared vs. verified connectivity; typed dependency edges) and the algorithms that reason over that vocabulary (route intelligence, time-travel diffing, what-if simulation). Everything in this review is organized to protect that distinction, because it is also the product’s main defensible claim against existing tools.

The closest real analogue is BloodHound, not Ligolo-ng or Mythic: BloodHound turned “who can reach what” in Active Directory into a queryable graph with disciplined edge semantics. RHYFTWALKER is the same move applied to pivot infrastructure instead of AD relationships. Section 13 treats that comparison seriously rather than claiming unqualified novelty.

## 2. Product Architecture

### 2.1 Layered view

Seven cooperating layers, bottom to top:

1. **Adapter layer** (`adapters/`) — translates tool-specific state (Ligolo-ng, Chisel, manual import, simulated) into normalized domain events. Nothing above this layer ever sees tool-specific shapes.
2. **Domain / graph core** (`graph/`, `intelligence/`) — Pydantic domain models plus a NetworkX-backed analysis graph: route intelligence, dependency resolution, SPOF detection.
3. **Persistence layer** (`repositories/`, `models/`) — PostgreSQL via SQLAlchemy + Alembic. An append-only event log is the system of record; current-state tables are materialized views over it.
4. **Service layer** (`services/`) — orchestration: `SnapshotService`, `SimulationService`, `ConnectivityVerificationService` (scope-enforced, rate-limited).
5. **API layer** (`api/`) — versioned FastAPI routers (`/api/v1/`) plus one WebSocket endpoint for live tunnel-health push.
6. **Presentation layer** (`frontend/`) — React + TypeScript + Vite, Cytoscape.js for the topology canvas, feature folders matching the nav sections.
7. **Cross-cutting** — `core/` (config, auth, logging), `events/` (the domain event bus feeding both persistence and the audit log), `monitoring/` (health probes, broadcast).

### 2.2 Component interaction diagram

```
 ┌───────────────────────────────────────────────────────────┐
 │ Adapters │
 │ Manual Simulated Ligolo-ng(RO) Chisel(RO) │
 └──────────────────────────┬────────────────────────────────┘
 │ normalized domain events
 ▼
 ┌───────────────────────┐
 │ Event Bus │──────────────┐
 └──────────┬────────────┘ │
 │ append │ broadcast
 ▼ ▼
 ┌───────────────────────┐ ┌─────────────────────┐
 │ Event Log (Postgres) │ │ WebSocket Gateway │
 │ + materialized state │ └─────────┬───────────┘
 └──────────┬────────────┘ │
 │ read │ push
 ▼ ▼
 ┌────────────────────────────────┐ ┌───────────────┐
 │ Graph Core (NetworkX, in-mem, │ │ Frontend │
 │ rebuilt/cached per operation) │◄────────┤ (React + │
 │ route intel · SPOF · diffing │ REST │ Cytoscape.js) │
 └────────────────────────────────┘ └───────────────┘
 ▲
 │ clone-and-mutate (never writes back)
 ┌─────────┴─────────┐
 │ Simulation Service │
 └────────────────────┘
```

Postgres is the single source of truth; the NetworkX graph is a disposable, rebuildable analysis structure, never the system of record. That single decision is what makes both the Time Machine (replay events to sequence *N*, rebuild) and What-if Simulation (clone the rebuilt graph, mutate the clone, discard it) straightforward instead of bolted-on.

## 3. Repository Structure

Your proposed structure is sound; the only changes are additive, not a rewrite:

```
backend/
 app/
 api/ # versioned FastAPI routers + websocket gateway
 core/ # config, auth, logging, exceptions
 models/ # SQLAlchemy ORM models
 schemas/ # Pydantic request/response + adapter-input schemas
 repositories/ # query layer; every query filtered by operation_id
 services/ # SnapshotService, SimulationService, VerificationService...
 graph/ # NetworkX graph construction + caching/invalidation
 intelligence/ # route algorithms, SPOF, dependency traversal, cost model
 adapters/ # TunnelAdapter ABC + manual/simulated/ligolo/chisel
 monitoring/ # health polling, websocket broadcast
 simulation/ # clone-and-mutate engine (isolated from graph/ writes)
 snapshots/ # snapshot/diff logic over the event log
 events/ # event bus, event type registry
 tests/
frontend/
 src/
 components/ # shared/dumb components
 features/
 topology/ routes/ monitoring/ simulation/ history/ operations/
 hooks/ services/ types/ layouts/ pages/
infrastructure/
 docker/
docs/
 architecture/ api/ development/
tests/
 unit/ integration/ fixtures/
```

One suggestion in Section 16: resist adding a generic adapter plugin-discovery mechanism until there is a third adapter author who is not you — a plain `{name: class}` registry is enough for four known adapters.

## 4. Database Entity-Relationship Design

All entities use UUID primary keys and belong (directly or transitively) to an `Operation`. Evidence provenance (`evidence_source`, timestamps) is carried on every observed/imported entity, not bolted on later.

**Operation**

| Field | Type | Notes |
| --- | --- | --- |
| id | UUID PK |  |
| name | text |  |
| status | enum | active / archived |
| scope\_definition | JSON | authorized target networks/hosts — the input to scope enforcement |
| created\_at / updated\_at | timestamp |  |

**Host**

| Field | Type | Notes |
| --- | --- | --- |
| id | UUID PK |  |
| operation\_id | FK → Operation |  |
| hostname | text | nullable |
| primary\_role | enum | operator / pivot / target / unknown |
| first\_seen\_at / last\_seen\_at | timestamp |  |
| evidence\_source | text | adapter name or “manual” |

**NetworkInterface** — `host_id` FK, `ip_address`, `interface_name` (nullable), `network_id` FK → Network (nullable).

**Network** — `operation_id` FK, `cidr`, `label`, `is_target_scope` bool (feeds scope enforcement directly).

**Tunnel**

| Field | Type | Notes |
| --- | --- | --- |
| id | UUID PK |  |
| operation\_id | FK |  |
| tunnel\_type | enum | socks / port\_forward / reverse\_tunnel / other |
| technology | enum | ligolo / chisel / manual / simulated |
| source\_host\_id / target\_host\_id | FK → Host | target nullable (listener with no fixed peer) |
| state | enum | CONNECTED / REACHABLE / UNKNOWN / DISCONNECTED |
| state\_updated\_at / last\_verified\_at | timestamp | last\_verified\_at nullable until a probe succeeds |
| evidence\_source | text |  |

**Listener** — `tunnel_id` FK (nullable), `host_id` FK, `port`, `protocol`. (See Section 16 on whether this earns separate-entity status at MVP.)

**Route** (materialized/derived, occasionally operator-declared) — `operation_id`, source/destination network or host, an ordered `RoutePath` association to `Tunnel` rows, `verification_status` (THEORETICAL / DECLARED / VERIFIED), `cost`, `computed_at`.

**Dependency** — `dependent_tunnel_id` FK → Tunnel, `depends_on_tunnel_id` FK → Tunnel, `dependency_type` (routing / process / host\_availability). Self-referential through this join entity.

**ConnectivityProbe** — `operation_id`, `target`, `initiated_at/completed_at`, `result` (success/fail/timeout), `authorized` bool (must resolve true against `Operation.scope_definition` or the probe is rejected and logged), `initiated_by`.

**Snapshot** — `operation_id`, `label`, `created_at`, and a pointer (`event_sequence`) rather than a full graph copy — see Section 9 for why.

**Event** — `operation_id`, `sequence` (monotonic per operation), `event_type`, `payload` JSON, `occurred_at`, `source` (adapter / user / system). This table *is* both the audit log and the Time Machine’s substrate.

Relationships: `Operation` 1–\* `Host`/`Network`/`Tunnel`/`Snapshot`/`Event`; `Host` 1–\* `NetworkInterface`; `Tunnel` \*–\* `Dependency` (self-referential); `Route` \*–\* `Tunnel` via ordered `RoutePath`.

## 5. Graph Model Design

Use a directed **multigraph** (NetworkX `MultiDiGraph`), because parallel tunnels between the same two hosts are a realistic operational case, not an edge case to design around.

**Node types:** `OperatorNode`, `HostNode`, `InterfaceNode`, `NetworkNode`, `TunnelEndpointNode`, `ListenerNode`.

**Edge types (directed, typed):**

- `HAS_INTERFACE` (Host → Interface)
- `MEMBER_OF` (Interface → Network)
- `TUNNELS_TO` (TunnelEndpoint → TunnelEndpoint) — carries `tunnel_id`, `state`, `technology`
- `LISTENS_ON` (Host → Listener)
- `DEPENDS_ON` (Tunnel → Tunnel)

`ROUTES_THROUGH` is deliberately **not** stored — it is always computed on demand by the route engine, so a derived path can never silently go stale relative to the tunnels it’s built from.

Every edge carries `evidence_source`, `verification_status`, and `last_updated_at`. This is the mechanical enforcement of the “never represent unverified assumptions as established facts” requirement — it is not a UI convention layered on top, it is a property the graph cannot be built without.

Construction pattern: build the NetworkX graph **in memory, per operation, on demand**, from the relational store; cache it; invalidate the cache on any mutating event from the bus. Postgres is truth; NetworkX is disposable. This is what Section 9’s snapshot and simulation designs both lean on.

## 6. Adapter Interface Specification

Conceptual contract (no code yet, per your instruction):

```
class TunnelAdapter(ABC):
 name: str
 read_only: bool = True

 async def discover(self, operation_id) -> list[NormalizedEvent]
 async def poll_health(self, operation_id) -> list[TunnelHealthUpdate]
 def capabilities(self) -> AdapterCapabilities
```

`AdapterCapabilities` exposes flags (`supports_discovery`, `supports_health_polling`, `supports_declared_import_only`) so the UI and the verification-status model can represent each adapter’s *actual* capability rather than a uniform fiction.

- **ManualImportAdapter** — `supports_declared_import_only=True`. Parses an operator-authored YAML/JSON topology description. Everything it produces is `DECLARED`, never `VERIFIED`, until a `ConnectivityProbe` confirms it independently.
- **SimulatedAdapter** — generates synthetic topologies for demos and tests; `evidence_source` is always tagged `simulated` so it can never leak into a real operation’s intelligence by accident.
- **LigoloNGAdapter** — Ligolo-ng exposes a control surface on its proxy server, but the exact endpoints must be verified against the specific Ligolo-ng release in use before implementation; this review deliberately does not assume a fixed, stable API shape across versions, and the adapter should fail loudly rather than silently on an unexpected response.
- **ChiselAdapter** — Chisel is intentionally minimal and does not expose a rich runtime introspection API. This adapter will likely be the weakest of the four, realistically closer to “manual declaration plus a liveness check” (process presence, TCP-connect to the declared port) than true discovery. That limitation should be stated plainly in the product’s own documentation, not glossed over — see Risk 1 in Section 12.

## 7. API Endpoint Specification

Versioned under `/api/v1/`. REST for state, one WebSocket for live push.

| Method & Path | Purpose |
| --- | --- |
| GET / POST `/operations` | list / create operations |
| GET `/operations/{id}` | operation detail |
| GET `/operations/{id}/topology` | full graph for rendering |
| GET / POST `/hosts`, GET `/hosts/{id}` | host CRUD |
| GET / POST `/tunnels`, PATCH `/tunnels/{id}/state` | tunnel CRUD + state transition |
| GET `/routes?source=&destination=` | route lookup |
| POST `/routes/analyze` | ad-hoc route-intelligence query (alt paths, cost breakdown) |
| GET `/dependencies/{tunnel_id}` | dependency chain for one tunnel |
| POST `/connectivity-probes` | scope-checked, rate-limited verification request |
| GET / POST `/snapshots` | list / take snapshots |
| GET `/snapshots/diff?from=&to=` | structural diff between two snapshots |
| POST `/simulations` | hypothetical event list in → impact report out; never persisted |
| GET `/events` | paginated audit/event log |
| WS `/ws/operations/{id}` | live tunnel-state changes and new events |

## 8. Route Intelligence Algorithm Design

- **Cost model:** edge weight = hop penalty × a verification-status multiplier (VERIFIED cheapest, DECLARED moderate, THEORETICAL expensive). This is the mechanism that keeps a mathematically valid but unproven path from outranking a slower, proven one — it is the algorithmic expression of Module B’s central requirement, not a cosmetic weighting choice.
- **Shortest path:** Dijkstra (`networkx.dijkstra_path`) over the weighted graph, restricted by default to CONNECTED/REACHABLE edges, with an explicit flag to include UNKNOWN/DISCONNECTED for “what paths existed historically” queries.
- **Alternative paths:** k-shortest-simple-paths, capped at a configurable *k* (default 5) to avoid combinatorial blow-up on dense graphs.
- **Dependency traversal:** reverse-BFS over `DEPENDS_ON` edges from a tunnel, to answer “what else breaks if this fails.”
- **SPOF identification:** for the graph sizes a single engagement actually produces (tens to low hundreds of nodes, not thousands), brute-force removal-and-reachability-recheck per node/edge is both computationally cheap and more honest than an approximate articulation-point algorithm that doesn’t understand edge *state* — recommend this over a cleverer graph-theory shortcut at this scale.
- **Route explanation:** return a structured object (chosen hops, each hop’s tunnel and state, cost breakdown versus the alternatives considered) — prose explanation, if ever wanted, is a presentation-layer formatting step over that structure, not a separate algorithm.

## 9. Snapshot & Simulation Design

A **Snapshot** is `operation_id + event sequence number`, not a full graph copy — taking one is near-free; materializing it (rebuilding the graph as of that sequence) happens lazily, on read, and is cached. **Diffing** two snapshots rebuilds both graphs and runs a structural comparison, producing exactly the categories Module D asked for (new/removed hosts, new/removed relationships, changed tunnel states, new/lost paths, changed dependencies) as a single diff object — the UI’s “visual representation of topology changes” is a rendering of that object, never an ad hoc live comparison of two raw graphs.

**Simulation:** deep-copy the in-memory NetworkX graph, apply the hypothetical mutation (remove a node/edge, flip a state), re-run route intelligence and SPOF detection against the copy only, return the impact report. Postgres is never touched. This should be covered by an explicit test (Section 11) asserting zero writes during a simulation run, rather than trusted to code review alone.

## 10. Security Model

- **AuthN:** standard OAuth2/JWT flow via an established library — do not hand-roll crypto.
- **AuthZ:** operation-level membership, enforced at the **repository** layer (every query filtered by `operation_id` plus a membership check), not only at the API boundary — this is what actually prevents cross-operation data leakage.
- **Scope enforcement:** `Operation.scope_definition` is the sole authority for what a `ConnectivityProbe` may target; any probe outside it is rejected and the rejection itself is logged as a security event. This is the single most load-bearing control in the system, because it is the only module that reaches out over the network on the platform’s own initiative.
- **Rate limiting:** token-bucket per operation on the probe endpoint, conservative by default, operator-adjustable upward, never unbounded.
- **Audit logging:** every mutating action (declared tunnel, probe run, simulation, snapshot) is recorded as an `Event` with actor and timestamp — the audit log and the Time Machine are the same event store, viewed two ways.
- **Secrets:** adapter credentials (e.g. a Ligolo-ng proxy token) via environment-based config or a secrets file excluded from version control; encrypted at rest if persisted at all.
- **Input validation:** Pydantic schemas at every external boundary. Adapter output is untrusted input until validated — not internal state by default.

## 11. Testing Strategy

- **Unit:** graph algorithms tested against hand-built fixture graphs with known-correct answers, including deliberately pathological cases — disconnected components, cycles, parallel multi-edges, a graph where every edge is UNKNOWN.
- **Integration:** FastAPI + HTTPX async client against a test Postgres instance (Docker Compose test profile); full request → DB → response round-trips for core CRUD and analysis endpoints.
- **Adapters:** Manual and Simulated get full coverage immediately. Ligolo-ng/Chisel adapters get **contract tests against recorded fixture responses** in default CI; live-tool integration against a real lab instance belongs in a separate, manually triggered suite, not the default pipeline.
- **Simulation isolation:** an explicit test asserting a simulation run produces zero writes to the persistent store.
- **Characterization:** a rough benchmark of how the algorithms scale as node/edge counts grow into the hundreds, so later performance decisions are based on measurement, not assumption.

## 12. Technical Risks

1. **Chisel has no real management API.** The ChiselAdapter is the weakest link in the adapter framework and may end up closer to “declaration plus a liveness check” than true discovery. Mitigation: state this honestly in the adapter’s own `capabilities()` output and documentation rather than overselling “Chisel integration.”
2. **Ligolo-ng’s control surface can change across releases** without a stability guarantee. Mitigation: version-pin the adapter against tested releases; fail loudly on an unexpected response shape rather than guessing.
3. **Graph-size assumptions** hold for pivot-focused internal engagements (tens to low hundreds of nodes) but not necessarily for a company-wide assessment; the brute-force SPOF approach should be revisited only if real usage data shows it’s actually a bottleneck.
4. **The declared/verified distinction is the product’s entire trust model.** If the UI ever renders a DECLARED tunnel with the same visual weight as a VERIFIED one, the central value proposition is undermined — this is a design-discipline risk, not just a technical one, and worth a standing visual-review check.
5. **Concurrent multi-operator editing:** two operators working one Operation simultaneously can produce event-ordering races (two adapters reporting conflicting state for the same tunnel near-simultaneously). Needs an explicit conflict rule (e.g. last-write-wins by `occurred_at`, or priority by adapter type) decided in Phase 2, not left implicit — see Section 17.
6. **Scope creep toward C2/automation territory.** Module F and any future “smart” feature are a standing temptation to grow into Mythic/CALDERA’s space. Section 13 exists specifically to keep that boundary explicit.

## 13. Competitive Assessment

- **Ligolo-ng / Chisel** create and operate tunnels; RHYFTWALKER explicitly does not, and only observes what they (or manual SSH/socat setups) produce. There is no functional overlap as long as adapters stay read-only — which the master vision already mandates, and this review agrees should stay a hard boundary rather than a near-term convenience to relax.
- **Mythic / MITRE CALDERA** are C2 and adversary-emulation frameworks with agents, tasking, and execution loops. RHYFTWALKER has none of that — it is pure infrastructure cartography. The real overlap risk isn’t functional, it’s *positioning*: all of these tools claim to improve “situational awareness.” The honest, narrower differentiation claim is specifically pivot/tunnel-dependency modeling with evidence grading and historical diffing — a slice neither tool focuses on, since their topology views (where present) are agent/host-centric, not tunnel-dependency-centric.
- **Closest real analogue: BloodHound.** Its innovation was turning Active Directory reachability into a disciplined, queryable graph. RHYFTWALKER applies the same move to pivot infrastructure. The defensible claim is depth and discipline (verification-status modeling, time-travel diffing, what-if simulation as first-class, not bolted-on, features), not category invention — bespoke internal scripts and informal community tooling for pivot visualization already exist, so “first tool to do this” would be an unsupported claim and should not appear in the product’s own marketing.

## 14. Development Milestones & Implementation Order

Your ten phases are the right shape. One structural suggestion: fold a *thin vertical slice* of the graph engine (shortest path + reachability only) into Phase 2, so the first real milestone is an end-to-end, testable product rather than three phases of pure scaffolding before anything answers a real query:

1. Architecture (this document) + repo scaffold.
2. Data model + migrations + CRUD API **+ minimal graph engine** (shortest path, reachability) — first genuinely testable milestone.
3. Full route intelligence (alt paths, SPOF, dependency analysis, cost model).
4. Frontend shell + topology visualization (Module A), consuming Phase 2/3 APIs.
5. Adapter framework — Manual + Simulated first (no external dependency, fastest to end-to-end testing); Ligolo-ng/Chisel as a follow-up sub-phase once the contract is proven.
6. Tunnel health monitoring + WebSocket live updates.
7. Operation Time Machine (formalize the event store + diffing).
8. What-if Simulation.
9. Reporting + optional AI assistant (Module F) — correctly last, since it depends on everything else being real.
10. Integration testing, deployment, documentation.

## 15. Recommended MVP

Manual + Simulated adapters, core data model, the topology graph (Module A), and Route Intelligence (Module B) with the verification-status distinction fully enforced — no live monitoring, no Time Machine, no simulation, no AI assistant yet. This validates the central hypothesis (a verification-graded pivot graph with route intelligence is genuinely useful) without betting the first release on Ligolo-ng/Chisel API stability or the more speculative later modules. Tunnel Health and the Time Machine are the next two additions, in that order, because health state feeds route verification directly, and the Time Machine is nearly free once the event store already exists.

## 16. Simplification Recommendations

- Consider whether `Listener` earns status as a fully separate entity at MVP, or whether `port`/`protocol` can live directly on `Tunnel` until a case appears for a listener with no associated tunnel.
- Launch the route cost model with just hop count × verification multiplier. A fuller “latency estimate” input needs active probing data that won’t exist until Module C is built — an elaborate cost model has nothing real to weight against before then.
- Skip a generic adapter plugin-discovery mechanism at MVP; a plain name→class registry is enough until a third adapter author who isn’t you shows up.

## 17. Open Questions for Your Approval

1. Confirm the reordered phase plan (minimal graph engine folded into Phase 2) versus keeping your original phase boundaries exactly as written.
2. Confirm the MVP scope in Section 15, or name a module to add or remove.
3. Decide now, not later, the event-ordering conflict rule for concurrent adapter reports on the same tunnel (Risk 5).
4. Confirm PostgreSQL from day one versus SQLite for early local dev with a documented migration path.

---

*Awaiting your approval before Phase 1 implementation begins, per your instructions.*
