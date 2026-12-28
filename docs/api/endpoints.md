# RHYFTWALKER API Reference

Current state as of Phase 3 (Stage 3.3, locally verified: 55 tests
passed, 1 non-blocking warning). All endpoints are under `/api/v1`.
This is a living reference to the whole current API surface, not a
per-phase log -- see `docs/development/PHASE_1_LOG.md`,
`PHASE_2_LOG.md` and `PHASE_3_LOG.md` for what was delivered when and
why.

Every `uuid.UUID`-typed parameter below is validated by FastAPI/Pydantic
before any handler code runs: a malformed UUID anywhere -- path or
query -- returns `422 Unprocessable Entity` automatically. That is not
repeated under every endpoint below.

## Health

`GET /health` -- `{"status": "ok", "service": "rhyftwalker-backend"}`.
No parameters, no auth. (Phase 1)

## Operations

- `POST /operations` -- body `{"name": str, "scope_definition"?: dict}`
  -> `201` `OperationRead` (`id`, `name`, `status`, `scope_definition`,
  `created_at`). `status` defaults to `"active"`.
- `GET /operations` -- no parameters -> list of `OperationRead`.
- `GET /operations/{operation_id}` -> `OperationRead`, or `404` if no
  operation with that id exists.

(Phase 2)

## Hosts

- `POST /hosts` -- body `{"operation_id": uuid, "hostname"?: str,
  "primary_role"?: "operator"|"pivot"|"target"|"unknown",
  "evidence_source"?: str}` -> `201` `HostRead`.
- `GET /hosts?operation_id=<uuid>` -> list of `HostRead` for that
  operation.
- `GET /hosts/{host_id}` -> `HostRead`, or `404` if not found.

(Phase 2)

## Tunnels

- `POST /tunnels` -- body `{"operation_id": uuid, "tunnel_type":
  "socks"|"port_forward"|"reverse_tunnel"|"other", "technology":
  "ligolo"|"chisel"|"manual"|"simulated", "source_host_id": uuid,
  "target_host_id"?: uuid, "listener_port"?: int,
  "listener_protocol"?: str, "evidence_source"?: str}` -> `201`
  `TunnelRead`. `state` always starts `"unknown"` -- it is never set at
  creation, only by the state-report endpoint below.
- `GET /tunnels?operation_id=<uuid>` -> list of `TunnelRead`.
- `PATCH /tunnels/{tunnel_id}/state` -- body `{"state":
  "connected"|"reachable"|"unknown"|"disconnected", "source"?:
  "adapter"|"user"|"system", "occurred_at"?: ISO-8601 datetime,
  "reporter"?: str}` -> `{"applied": bool, "reason": str | null,
  "tunnel_id": str, "state": str}`.

  **Deterministic by design:** a report whose `occurred_at` is older
  than the tunnel's current `state_updated_at` is **not applied** --
  `applied: false`, `reason: "stale_relative_to_current_state"`, and
  the tunnel's `state` in the response reflects what it already was,
  unchanged. The stale report is still recorded in the Event log (see
  `GET /events`) with that same outcome in its payload -- never
  silently dropped. `404` if `tunnel_id` doesn't exist.

(Phase 2; the deterministic-staleness rule was an explicit design
decision approved before Phase 2 implementation began)

## Dependencies

- `POST /dependencies` -- body `{"dependent_tunnel_id": uuid,
  "depends_on_tunnel_id": uuid, "dependency_type":
  "routing"|"process"|"host_availability"}` -> `201` `DependencyRead`.
- `GET /dependencies/{tunnel_id}` -> list of `DependencyRead` where
  `dependent_tunnel_id` matches -- **one hop only**. A tunnel with no
  direct dependents and a tunnel that doesn't exist at all both return
  `[]` -- this endpoint has never distinguished the two, and Stage 3.3
  did not change that.
- `GET /dependencies/{tunnel_id}/impact` -> `200`
  `{"tunnel_id": uuid, "impacted_tunnel_ids": [uuid, ...]}` -- the
  **full transitive closure**: every tunnel that depends, directly or
  through a chain of other tunnels, on `tunnel_id`. Unlike the one-hop
  endpoint above, this one `404`s if `tunnel_id` doesn't exist at all
  (it needs the tunnel's `operation_id` to build the right dependency
  graph regardless, so the existence check costs nothing extra). A
  tunnel that exists but has no dependents returns `200` with
  `impacted_tunnel_ids: []` -- empty and missing are deliberately
  different outcomes here.

(Phase 2 for the first two; `/impact` is Stage 3.1 algorithm + Stage
3.2 endpoint of Phase 3)

## Routes

- `POST /routes/analyze` -- body `{"operation_id": uuid,
  "source_host_id": uuid, "destination_host_id": uuid}` -> `200`
  `{"reachable": bool, "detail": str | null, "hops": [...], "total_cost":
  float | null}`. A missing host or no path is `reachable: false` with
  a `detail` message and `hops: []` -- never a `404`.
- `GET /routes/reachable?operation_id=<uuid>&source_host_id=<uuid>` ->
  `{"source_host_id": str, "reachable_host_ids": [str, ...]}`.
  **Unlike `/analyze`, this one does `404`** if `source_host_id` isn't
  in the operation's graph -- a Phase 2 decision, unchanged here.
- `GET /routes/alternatives?operation_id=<uuid>&source_host_id=<uuid>
  &destination_host_id=<uuid>&k=<int, default 5, 1-20>` -> `200`
  `{"reachable": bool, "detail": str | null, "alternatives": [{"nodes":
  [str,...], "hops": [...], "total_cost": float}, ...]}`, ordered by
  increasing cost, capped at `k` results. `k` outside `[1, 20]` is
  `422`. Mirrors `/analyze`'s style: a missing or unreachable
  destination is `reachable: false` with `alternatives: []`, not a
  `404` -- deliberately consistent with its sibling endpoint, not with
  `/single-points-of-failure` below.
- `GET /routes/single-points-of-failure?operation_id=<uuid>
  &source_host_id=<uuid>&destination_host_ids=<uuid>&destination_host_ids=<uuid>...`
  (repeated query param; omit entirely for a vacuous but valid result)
  -> `200` `{"source_host_id": str,
  "already_unreachable_destination_host_ids": [str,...],
  "single_point_of_failure_hosts": [{"host_id": str,
  "affected_destination_host_ids": [str,...]}, ...],
  "single_point_of_failure_tunnels": [{"tunnel_id": str,
  "source_host_id": str, "target_host_id": str,
  "affected_destination_host_ids": [str,...]}, ...]}`.

  **Deliberately inconsistent with `/alternatives`:** `source_host_id`
  not present in the operation's graph is a `404` here, not a
  structured empty-ish response -- this endpoint has no single
  boolean "reachable" outcome to fall back on, so silently reporting
  "every destination is unreachable" for what is actually a bad
  `source_host_id` would read as a connectivity finding rather than an
  invalid parameter. A destination that genuinely is unreachable (as
  opposed to the source being invalid) is still handled gracefully, in
  `already_unreachable_destination_host_ids`, not as an error. Omitting
  `destination_host_ids` is accepted and returns every list empty
  rather than a `422` -- "find SPOFs for zero destinations" is treated
  as a meaningful, if vacuous, question.

(`/analyze` and `/reachable`: Phase 2. `/alternatives` and
`/single-points-of-failure`: Stage 3.1 algorithms + Stage 3.2
endpoints, Phase 3)

## Events

- `GET /events?operation_id=<uuid>&limit=<int, default 100, max 500>`
  -> list of `EventRead` (`id`, `operation_id`, `event_type`,
  `payload`, `source`, `occurred_at`, `ingested_at`), newest first.
  This is the append-only audit log every mutating action writes to --
  including rejected (stale) tunnel-state reports, which still appear
  here with `payload.applied == false`.

(Phase 2)

## Not yet implemented

No authentication or authorization exists on any endpoint above --
flagged since Phase 2, still true. No WebSocket endpoint exists yet
(Phase 6). No endpoint persists a computed route, alternative path, or
SPOF result to the `Route`/`RouteStep` tables -- every route-intelligence
endpoint above computes on demand and returns, nothing more.
