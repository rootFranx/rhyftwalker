# RHYFTWALKER API Reference

Current state as of version 0.7.0. All endpoints are under `/api/v1`.
This is a living reference to the whole current API surface, not a
per-phase log -- see `docs/development/PHASE_1_LOG.md`,
`PHASE_2_LOG.md`, `PHASE_3_LOG.md`, `PHASE_4_LOG.md` and
`PHASE_5_LOG.md` for what was delivered when and why.

Every `uuid.UUID`-typed parameter below is validated by FastAPI/Pydantic
before any handler code runs: a malformed UUID anywhere -- path or
query -- returns `422 Unprocessable Entity` automatically. That is not
repeated under every endpoint below.

These rules also hold everywhere, and are not repeated:

- A referenced record that does not exist is `404`. One that belongs to a
  different operation is `422`.
- `PATCH` changes only the fields sent. A field it does not list is `422`,
  not ignored.
- Lists are ordered oldest first, and updating a record does not move it.
- Every request except `/health`, `/health/ready` and `POST /session` needs
  `Authorization: Bearer <token>`; without a valid one it is `401`. Get one for
  a script with `rhyftwalker token`; see `docs/security.md`.
- A body must be `application/json` (`415`), at most 10 MB (`413`) and sent
  with its length (`411`). An unknown `Host` is `421`; an `Origin` that is not
  the interface is `403`.
- Anything that would change an archived operation is `409`.
- Hosts, networks, interfaces, tunnels and routing entries all carry
  `evidence_source`, `review_status` (`discovered`, `confirmed` or
  `rejected`), `confirmed_fields` (set by an operator, never overwritten by
  a source), `last_observed_at` and `is_stale`. Lists leave out rejected
  records; hosts, networks and tunnels accept `include_rejected=true`.

## Health

`GET /health` -- `{"status": "ok", "service": "rhyftwalker-backend"}`.
- `GET /health/ready` -- `200` when the database answers, otherwise `503`.

## Session

- `POST /session` -- `{"code": str}` from a sign-in link -> `201` with `token`
  and `expires_at`. A code works once.
- `GET /session` -- what the token sent is, and when it ends.
- `POST /session/activity` -- `204`. Someone is using the browser. Nothing else
  delays the end of an unused session.
- `DELETE /session` -- `204`. Ends it at once.

## Operations

- `POST /operations` -- body `{"name": str, "scope_definition"?: dict}`
  -> `201` `OperationRead` (`id`, `name`, `status`, `scope_definition`,
  `created_at`). `status` defaults to `"active"`.
- `GET /operations` -- no parameters -> list of `OperationRead`.
- `GET /operations/{operation_id}` -> `OperationRead`, or `404` if no
  operation with that id exists.
- `PATCH /operations/{operation_id}` -- `name`, `status`
  (`"active"|"archived"`). Archiving is `409` while a discovery job runs.
- `GET /operations/{operation_id}/contents` -- how many of each record it holds.
- `POST /operations/{operation_id}/delete` -- `{"confirm_name": str,
  "erase_history"?: bool}` -> `204`. Permanent. `409` unless it is archived
  and the name matches exactly.
- `GET /operations/deleted` -- what is left of deleted operations.

## Removing records

- `GET /records/{type}/{id}/removal` -> `{"name", "also_removes": [...],
  "blockers": [str, ...]}`. `type` is `host`, `network`, `interface` or
  `tunnel`.
- `DELETE /records/{type}/{id}` -- `204`, or `409` with the reasons. Only for
  records entered by hand that nothing else refers to; the rules are in
  `docs/operations.md`.

## Hosts

- `POST /hosts` -- body `{"operation_id": uuid, "hostname"?: str,
  "primary_role"?: "operator"|"pivot"|"target"|"unknown",
  "evidence_source"?: str}` -> `201` `HostRead`.
- `GET /hosts?operation_id=<uuid>` -> list of `HostRead` for that
  operation.
- `GET /hosts/{host_id}` -> `HostRead`, or `404` if not found.
- `PATCH /hosts/{host_id}` -- any of `hostname`, `primary_role`,
  `evidence_source` -> `HostRead`. (Phase 4)

(Phase 2)

## Networks

- `POST /networks` -- body `{"operation_id": uuid, "cidr": str, "label"?:
  str, "is_target_scope"?: bool}` -> `201` `NetworkRead`. `cidr` must be a
  network address: `10.0.0.5/24` is `422`. The same range can be recorded
  more than once, because separate sites often reuse one; each stays its
  own network.
- `GET /networks?operation_id=<uuid>` -> list of `NetworkRead`.
- `GET /networks/{network_id}` -> `NetworkRead`.
- `PATCH /networks/{network_id}` -- `label`, `is_target_scope`. The range
  is fixed, since recorded addresses were checked against it.

(Phase 4)

## Network interfaces

- `POST /network-interfaces` -- body `{"host_id": uuid, "ip_address": str,
  "network_id"?: uuid, "interface_name"?: str}` -> `201`
  `NetworkInterfaceRead`. The address must be inside the network, if given.
- `GET /network-interfaces?operation_id=<uuid>` -> list of
  `NetworkInterfaceRead`.
- `PATCH /network-interfaces/{interface_id}` -- `network_id`,
  `interface_name`.

(Phase 4)

## Tunnels

- `POST /tunnels` -- body `{"operation_id": uuid, "tunnel_type":
  "socks"|"port_forward"|"reverse_tunnel"|"other", "technology":
  "ligolo"|"chisel"|"manual"|"simulated", "source_host_id": uuid,
  "target_host_id"?: uuid, "listener_port"?: int,
  "listener_protocol"?: str, "listener_address"?: str,
  "forwards_to"?: str, "evidence_source"?: str}` -> `201`
  `TunnelRead`. `forwards_to` is where a single forwarded port comes out,
  as the target host sees it: `10.5.0.20:443`. Anything else is `422`. `state` always starts `"unknown"` -- it is never set at
  creation, only by the state-report endpoint below.
- `GET /tunnels?operation_id=<uuid>` -> list of `TunnelRead`.
- `GET /tunnels/{tunnel_id}` -> `TunnelRead`. It includes
  `state_updated_at` (when the state was last reported; null if never) and
  `last_verified_at` (when a connected tool last confirmed the state).
- `PATCH /tunnels/{tunnel_id}` -- `target_host_id`, `listener_port`,
  `listener_protocol`, `listener_address`, `forwards_to`,
  `evidence_source`. Not `state`: that only changes
  through a report, below. (Phase 4)
- `PATCH /tunnels/{tunnel_id}/state` -- body `{"state":
  "connected"|"reachable"|"unknown"|"disconnected", "source"?:
  "user", "occurred_at"?: ISO-8601 datetime,
  "reporter"?: str}` -> `{"applied": bool, "reason": str | null,
  "tunnel_id": str, "state": str}`.

  **Deterministic by design:** a report whose `occurred_at` is older
  than the tunnel's current `state_updated_at` is **not applied** --
  `applied: false`, `reason: "stale_relative_to_current_state"`, and
  the tunnel's `state` in the response reflects what it already was,
  unchanged. The stale report is still recorded in the Event log (see
  `GET /events`) with that same outcome in its payload -- never
  silently dropped. `404` if `tunnel_id` doesn't exist.

  `occurred_at` must carry a UTC offset and be no more than five minutes
  in the future, otherwise `422`. (Phase 4)

(Phase 2; the deterministic-staleness rule was an explicit design
decision approved before Phase 2 implementation began)

## Dependencies

- `POST /dependencies` -- body `{"dependent_tunnel_id": uuid,
  "depends_on_tunnel_id": uuid, "dependency_type":
  "routing"|"process"|"host_availability"}` -> `201` `DependencyRead`.
  A tunnel depending on itself is `422`; an exact repeat is `409`.
- `GET /dependencies?operation_id=<uuid>` -> every `DependencyRead` in the
  operation. (Phase 4)
- `PATCH /dependencies/{dependency_id}` -- `dependent_tunnel_id`,
  `depends_on_tunnel_id`, `dependency_type`.
- `DELETE /dependencies/{dependency_id}` -- `204`. The tunnels stay.
- `GET /dependencies/{tunnel_id}` -> list of `DependencyRead` where
  `dependent_tunnel_id` matches -- **one hop only**, towards
  what this tunnel needs (the opposite direction from `/impact` below). A
  tunnel that depends on nothing and a tunnel that doesn't exist at all both return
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

What the answers mean, and what they do not claim: `docs/routing.md`.

- `GET /routes/trace?operation_id=<uuid>&source=<place>&destination=<place>`
  -> `RouteTrace`. `source` is `host:<id>` or `network:<id>`. `destination`
  can also be an address, a range or a hostname. Optional: `port`,
  `protocol` (`tcp`, `udp`) and `k` (1-20, default 5). One entry in
  `interpretations` for each record the destination fits, each with
  `outcome`, `summary`, `routes` best first, `unavailable` routes that
  something blocks, and `reasons` when there is no full route. Every step has
  its `evidence`, `basis`, `freshness`, `restrictions`, `assumptions` and
  `doubts`. A place given by id that is not in the operation is `404`; a
  name or address nothing is recorded for is `200` with a `detail`.
- `GET /routes/reach?operation_id=<uuid>&source=<place>` -> `RouteReach`:
  every host and network of the operation with its `outcome`, the weakest
  `basis` and `freshness` on the way, the tunnels used, and the `ports` if
  only those get there. `certain` is false when something on the best route is
  in doubt. With `ports` it is true only if every one of them has a route
  without doubt. Both endpoints follow the same rules and give the same
  `outcome` for the same places.

The next four ask from host to host. They keep their form, and since 0.7.0
take networks and what tunnels carry into account. A hop over a shared network
has `network_id`, and null for `tunnel_id` and `state`. Hosts of which only a
forwarded port is reached are not reachable here.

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
  increasing cost, capped at `k` results. Parallel tunnels are separate
  alternatives. `k` outside `[1, 20]` is
  `422`. Mirrors `/analyze`'s style: a missing or unreachable
  destination is `reachable: false` with `alternatives: []`, not a
  `404` -- deliberately consistent with its sibling endpoint, not with
  `/single-points-of-failure` below.
- `GET /routes/single-points-of-failure?operation_id=<uuid>
  &source_host_id=<uuid>&destination_host_ids=<uuid>&destination_host_ids=<uuid>...`
  (repeated query param; omit entirely for a vacuous but valid result, or
  send `every_host=true` for all other hosts)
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
  `payload`, `source`, `actor`, `entity_type`, `entity_id`, `occurred_at`,
  `ingested_at`), newest first. `actor` is `"operator"`, `"token: <name>"`, or
  null for background work and for events logged before version 0.6.0. Add
  `record_id=<uuid>` for one record, including one since removed.
  This is the append-only audit log every mutating action writes to --
  including rejected (stale) tunnel-state reports, which still appear
  here with `payload.applied == false`.

  Newest means most recently logged, so a late report sits where it
  arrived, not where it happened. For the next page, pass the last `id` as
  `before_id`. (Phase 4)

(Phase 2)

## Provenance (Phase 5)

- `GET /observations?operation_id=<uuid>&entity_id=<uuid, optional>` -- what
  each source last said about each record: `source_kind`, `source_name`,
  `data.fields`, `data.details`, `conflicts`, `first_observed_at`,
  `last_observed_at`, `missing_since`.
- `POST /observations/{id}/settle` -- `{"field": str, "use":
  "reported"|"recorded"}`. Settles one conflict; either way the field becomes
  confirmed.
- `POST /review` -- `{"operation_id": uuid, "action": "accept"|"reject",
  "items": [{"type": "host"|"network"|"interface"|"tunnel"|"route", "id":
  uuid}]}`. Accepting a rejected record restores it.
- `POST /hosts/{id}/merge`, `POST /networks/{id}/merge` -- `{"duplicate_id":
  uuid}`. The duplicate's attachments and evidence move over and it is
  removed. Networks must have the same range.
- `GET /routing-entries?operation_id=<uuid>` -- hosts' routing tables.

## Discovery (Phase 5)

- `GET|POST /discovery/scopes`, `PATCH|DELETE /discovery/scopes/{id}` -- the
  ranges a scan may contact. Create with `cidr` (at most 4,096 addresses),
  `exclusions`, `network_id` or `label`, and `authorised: true`, which is
  required. Loopback, link-local and multicast ranges are refused.
- `POST /discovery/jobs` -- `202`. `{"kind": "local", "operation_id", "host_id"?}`
  reads the backend machine's own interfaces. `{"kind": "remote",
  "operation_id", "scope_id", "options"?: {"ports" (at most 32),
  "timeout_seconds" (0.1-10), "concurrency" (1-128), "connections_per_second"
  (1-500), "resolve_names"}}` scans a scope. One job at a time per operation;
  a second is `409`.
- `GET /discovery/jobs?operation_id=<uuid>`, `GET /discovery/jobs/{id}`,
  `POST /discovery/jobs/{id}/stop`.
- `GET /discovery/collector` -- the standalone interface collector.
- `POST /discovery/imports` -- `{"operation_id", "host_id"?, "report"}` with
  the collector's output.

## Integrations (Phase 5)

- `GET|POST /integrations`, `PATCH|DELETE /integrations/{id}`,
  `POST /integrations/{id}/check` (reads the tool now).
- `GET /integrations/files` -- names of the files a connection can use.
- Ligolo-ng `config`: `url`, `username`, `password_file`, `verify_tls`.
  Chisel `config`: `url`, `log_file`, `verify_tls`. A password itself is
  never accepted. See `docs/integrations.md`.

## Not yet implemented

No WebSocket endpoint exists yet
(Phase 6). No endpoint persists a computed route, alternative path, or
SPOF result to the `Route`/`RouteStep` tables -- every route-intelligence
endpoint above computes on demand and returns, nothing more.
