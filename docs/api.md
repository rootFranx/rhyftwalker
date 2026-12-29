# API reference

Version 1.0.0. All endpoints are under `/api/v1`. With `RHYFTWALKER_API_DOCS=true`
the backend also serves interactive documentation at `/docs`.

These rules hold everywhere, and are not repeated below:

- A malformed UUID, in a path or a query, is `422`.
- A referenced record that does not exist is `404`. One that belongs to a
  different operation is `422`.
- `PATCH` changes only the fields sent. A field it does not list is `422`,
  not ignored.
- Lists are ordered oldest first, and updating a record does not move it.
- Every request except `/health`, `/health/ready` and `POST /session` needs
  `Authorization: Bearer <token>`; without a valid one it is `401`. Get one for
  a script with `rhyftwalker token`; see [security.md](security.md).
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

- `GET /health` -- `{"status": "ok", "service": "rhyftwalker-backend"}`.
- `GET /health/ready` -- `200` when the database answers, otherwise `503`.

## Session

- `POST /session` -- `{"code": str}` from a sign-in link -> `201` with `token`
  and `expires_at`. A code works once.
- `GET /session` -- what the token sent is, and when it ends.
- `POST /session/activity` -- `204`. Someone is using the browser. Nothing else
  delays the end of an unused session.
- `DELETE /session` -- `204`. Ends it at once.

## Operations

- `POST /operations` -- body `{"name": str, "scope_definition"?: dict}` and any
  of the engagement's fields -> `201` `OperationRead`. `status` starts
  `"active"`. The engagement's fields are `client`, `reference`, `description`,
  `starts_on` and `ends_on` (dates), `rules_of_engagement`, `notes`,
  `included_ranges` and `excluded_ranges` (lists of ranges or addresses).
- `GET /operations` -- no parameters -> list of `OperationRead`.
- `GET /operations/{operation_id}` -> `OperationRead`, or `404` if no
  operation with that id exists.
- `PATCH /operations/{operation_id}` -- `name`, `status`
  (`"active"|"archived"`) and the engagement's fields. Archiving is `409` while a discovery job runs.
- `GET /operations/{operation_id}/scope` -- the `window` of the engagement
  (`unset`, `before`, `open`, `after`), and the hosts, networks and scan ranges
  that are not simply inside it, each with its `standing`.
- `GET /operations/{operation_id}/scope/check?cidr=<range>&exclusions=<range>...`
  -- what a scan of that range would be answered: `allowed`, `detail`,
  `standing` and the number of `addresses`. Contacts nothing.
- `GET /operations/{operation_id}/contents` -- how many of each record it holds.
- `POST /operations/{operation_id}/delete` -- `{"confirm_name": str,
  "erase_history"?: bool}` -> `204`. Permanent. `409` unless it is archived
  and the name matches exactly.
- `GET /operations/deleted` -- what is left of deleted operations.

## Removing records

- `GET /records/{type}/{id}/removal` -> `{"name", "also_removes": [...],
  "blockers": [str, ...], "notes": int}`. `type` is `host`, `network`, `interface`,
  `tunnel` or `route`.
- `DELETE /records/{type}/{id}` -- `204`, or `409` with the reasons. Only for
  records entered by hand that nothing else refers to; the rules are in
  [operations.md](operations.md).

## Notes

What an operator wrote about a record. Archived operations refuse changes.

- `POST /notes` -- `{"entity_type": "host"|"network"|"interface"|"tunnel"|"route",
  "entity_id": uuid, "body": str}` (at most 10,000 characters) -> `201`.
- `GET /notes?operation_id=<uuid>&entity_id=<uuid, optional>`.
- `PATCH /notes/{id}` -- `body`. `DELETE /notes/{id}` -- `204`.

## Arrangement of the topology

Where things were put, not what is known about them, so it is not logged.

- `GET /operations/{id}/layout` -> `{"pins", "folded", "camera"}`. `folded` and
  `camera` are null until something was folded or the view was turned.
- `PATCH /operations/{id}/layout` -- any of the three; each replaces what was there.

## Report and export

Reading only, so they also work on an archived operation. All take `leave_out`, which
may be repeated: `client`, `notes`, `people`, `mac`, `evidence`, `events`. A field left
out is absent, not blank, and the answer lists what was left out.

- `GET /operations/{id}/report` -- the engagement report, one HTML page.
- `GET /operations/{id}/export` -- JSON with `format`, `format_version`, `made_at`,
  `latest_event_id`, `counts` and every record under the ids used everywhere else in
  this API. Rejected records are only counted.
- `GET /operations/{id}/export/{table}.csv` -- `hosts`, `networks`, `interfaces`,
  `tunnels`, `routes`, `dependencies`, `ports`, `notes` or `events`. A value that a
  spreadsheet would run as a formula gets a leading `'`. A table that `leave_out`
  names is `422`.

How connected tools are reached, and their error messages, are never included.

## Hosts

- `POST /hosts` -- body `{"operation_id": uuid, "hostname"?: str,
  "primary_role"?: "operator"|"pivot"|"target"|"unknown",
  "is_important"?: bool, "evidence_source"?: str}` -> `201` `HostRead`. With
  `ip_address`, and optionally `network_id` and `interface_name`, its first
  interface is recorded in the same step.
- `GET /hosts?operation_id=<uuid>` -> list of `HostRead` for that
  operation.
- `GET /hosts/{host_id}` -> `HostRead`, or `404` if not found.
- `PATCH /hosts/{host_id}` -- any of `hostname`, `primary_role`,
  `is_important`, `evidence_source` -> `HostRead`.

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

## Network interfaces

- `POST /network-interfaces` -- body `{"host_id": uuid, "ip_address": str,
  "network_id"?: uuid, "interface_name"?: str}` -> `201`
  `NetworkInterfaceRead`. The address must be inside the network, if given.
- `GET /network-interfaces?operation_id=<uuid>` -> list of
  `NetworkInterfaceRead`.
- `PATCH /network-interfaces/{interface_id}` -- `network_id`,
  `interface_name`.

## Tunnels

- `POST /tunnels` -- body `{"operation_id": uuid, "tunnel_type":
  "socks"|"port_forward"|"reverse_tunnel"|"other", "technology":
  "ligolo"|"chisel"|"manual"|"simulated", "source_host_id": uuid,
  "target_host_id"?: uuid, "listener_port"?: int,
  "listener_protocol"?: str, "listener_address"?: str,
  "forwards_to"?: str, "evidence_source"?: str}` -> `201`
  `TunnelRead`. `forwards_to` is where a single forwarded port comes out,
  as the target host sees it: `10.5.0.20:443`. Anything else is `422`.
  `state` always starts `"unknown"`; only a state report, below, changes it.
- `GET /tunnels?operation_id=<uuid>` -> list of `TunnelRead`.
- `GET /tunnels/{tunnel_id}` -> `TunnelRead`. It includes
  `state_updated_at` (when the state was last reported; null if never) and
  `last_verified_at` (when a connected tool last confirmed the state).
- `PATCH /tunnels/{tunnel_id}` -- `source_host_id`, `target_host_id`,
  `tunnel_type`, `technology` (`409` for a tunnel a tool reported),
  `listener_port`, `listener_protocol`, `listener_address`, `forwards_to`,
  `evidence_source`. Not `state`: that only changes
  through a report, below.
- `PATCH /tunnels/{tunnel_id}/state` -- body `{"state":
  "connected"|"reachable"|"unknown"|"disconnected", "source"?:
  "user", "occurred_at"?: ISO-8601 datetime,
  "reporter"?: str}` -> `{"applied": bool, "reason": str | null,
  "tunnel_id": str, "state": str}`.

  A report whose `occurred_at` is older
  than the tunnel's current `state_updated_at` is **not applied** --
  `applied: false`, `reason: "stale_relative_to_current_state"`, and
  the tunnel's `state` in the response reflects what it already was,
  unchanged. The stale report is still recorded in the Event log (see
  `GET /events`) with that same outcome in its payload. `404` if `tunnel_id` doesn't exist.

  `occurred_at` must carry a UTC offset and be no more than five minutes
  in the future, otherwise `422`.

## Routing entries

One line of a host's routing table.

- `POST /routing-entries` -- body `{"host_id": uuid, "destination": str}` with
  `gateway`, `tunnel_id` or `interface_name` for where it goes, and optionally
  `metric`, `network_id` (the recorded network meant, where a range exists more
  than once), `protocol` (`"tcp"|"udp"`, if only that gets through) and
  `evidence_source` -> `201`. `destination` is a range, an address or
  `"default"`. A tunnel must start at that host and be of a kind that carries
  routes.
- `GET /routing-entries?operation_id=<uuid>` -- every host's table.
- `PATCH /routing-entries/{id}` -- the same fields except `host_id`. The
  destination of a route a source reported is fixed (`409`).
- Remove one with `DELETE /records/route/{id}`.

## Dependencies

- `POST /dependencies` -- body `{"dependent_tunnel_id": uuid,
  "depends_on_tunnel_id": uuid, "dependency_type":
  "routing"|"process"|"host_availability"}` -> `201` `DependencyRead`.
  A tunnel depending on itself is `422`; an exact repeat is `409`.
- `GET /dependencies?operation_id=<uuid>` -> every `DependencyRead` in the
  operation.
- `PATCH /dependencies/{dependency_id}` -- `dependent_tunnel_id`,
  `depends_on_tunnel_id`, `dependency_type`.
- `DELETE /dependencies/{dependency_id}` -- `204`. The tunnels stay.
- `GET /dependencies/{tunnel_id}` -> list of `DependencyRead` where
  `dependent_tunnel_id` matches -- **one hop only**, towards
  what this tunnel needs (the opposite direction from `/impact` below). A
  tunnel that depends on nothing and a tunnel that doesn't exist at all both return
  `[]`.
- `GET /dependencies/{tunnel_id}/impact` -> `200`
  `{"tunnel_id": uuid, "impacted_tunnel_ids": [uuid, ...]}` -- the
  **full transitive closure**: every tunnel that depends, directly or
  through a chain of other tunnels, on `tunnel_id`. Unlike the one-hop
  endpoint above, this one is `404` if `tunnel_id` doesn't exist. A
  tunnel that exists but has no dependents returns `200` with
  `impacted_tunnel_ids: []`.

## Routes

What the answers mean, and what they do not claim: [routing.md](routing.md).

- `GET /routes/trace?operation_id=<uuid>&source=<place>&destination=<place>`
  -> `RouteTrace`. `source` is `host:<id>` or `network:<id>`. `destination`
  can also be an address, a range or a hostname. Optional: `port`,
  `protocol` (`tcp`, `udp`) and `k` (1-20, default 5). One entry in
  `interpretations` for each record the destination fits, each with
  `outcome`, `summary`, `routes` best first, `unavailable` routes that
  something blocks, and `reasons` when there is no full route. Every step has
  its `evidence`, `basis`, `freshness`, `restrictions`, `assumptions` and
  `doubts`. Steps and reasons have `actions`: what the operator can record to
  settle them, as a `form` with its `values` or a `page`. A place given by id that is not in the operation is `404`; a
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
  in the operation.
- `GET /routes/alternatives?operation_id=<uuid>&source_host_id=<uuid>
  &destination_host_id=<uuid>&k=<int, default 5, 1-20>` -> `200`
  `{"reachable": bool, "detail": str | null, "alternatives": [{"nodes":
  [str,...], "hops": [...], "total_cost": float}, ...]}`, ordered by
  increasing cost, capped at `k` results. Parallel tunnels are separate
  alternatives. `k` outside `[1, 20]` is
  `422`. As with `/analyze`, a missing or unreachable destination is
  `reachable: false` with `alternatives: []`, not a `404`.
- `GET /routes/single-points-of-failure?operation_id=<uuid>
  &source_host_id=<uuid>&destination_host_ids=<uuid>&destination_host_ids=<uuid>...`
  (repeated; without any, every list in the answer is empty, or
  send `every_host=true` for all other hosts)
  -> `200` `{"source_host_id": str,
  "already_unreachable_destination_host_ids": [str,...],
  "single_point_of_failure_hosts": [{"host_id": str,
  "affected_destination_host_ids": [str,...]}, ...],
  "single_point_of_failure_tunnels": [{"tunnel_id": str,
  "source_host_id": str, "target_host_id": str,
  "affected_destination_host_ids": [str,...]}, ...]}`.

  Unlike `/alternatives`, a `source_host_id` that is not in the operation is
  a `404`: an answer that everything is unreachable would look like a finding.
  Destinations with no route to begin with are listed in
  `already_unreachable_destination_host_ids`.

## Events

- `GET /events?operation_id=<uuid>&limit=<int, default 100, max 500>`
  -> list of `EventRead` (`id`, `operation_id`, `event_type`,
  `payload`, `source`, `actor`, `entity_type`, `entity_id`, `occurred_at`,
  `ingested_at`), newest first. `actor` is `"operator"`, `"token: <name>"`, or
  null for background work and for events logged before version 0.6.0.
  This is the append-only audit log every mutating action writes to --
  including rejected (stale) tunnel-state reports, which still appear
  here with `payload.applied == false`.

  Newest means most recently logged, so a late report sits where it
  arrived, not where it happened. For the next page, pass the last `id` as
  `before_id`.

  The whole log is searched, whatever has been read so far. `q` finds events
  whose every word occurs in a value, in the actor or in the kind of event, or
  that concern a record that has or had such a name. Also `event_type` (may be
  repeated), `source`, `record_id` (including one since removed), `since`,
  `until` (with a UTC offset) and `not_applied=true`.
- `GET /events/count` -- `{"total": int}` for the same filters.
- `GET /events/stream?operation_id=<uuid>&after=<event id, optional>` --
  server-sent events. Needs the `Authorization` header like everything else, so
  use `fetch` and not `EventSource`.

  | Event | Meaning |
  | --- | --- |
  | `ready` | `{"cursor", "reset"}`. Nothing is missed from here on. `reset` means that `after` was too far back to catch up from, so read everything again |
  | `change` | One `EventRead`, in the order of the log |
  | `beat` | Every 10 seconds. The connection still works |
  | `end` | `{"reason"}`: `session` (access has ended), `operation` (deleted) or `busy` (too many connections) |

  Each has an `id`. To continue after a lost connection, send the last one as
  `after`: nothing is left out and nothing is repeated.

## Alerts

- `GET /alerts?operation_id=<uuid>` -- `kind` (`tunnel_lost`, `tool_silent`,
  `conflict`, `stale`, `host_unreachable`), `status` (`active`, `recovered`,
  `closed`), `subject_type` and `subject_id`, `summary`, `occurrences`, and when
  it was raised, ended and acknowledged. One for each kind and record, however
  often it happens.
- `GET /alerts/counts` -- active and unacknowledged ones, by operation.
- `POST /alerts/acknowledge` -- `{"operation_id", "alerts": [{"id",
  "occurrence"}]}`. `occurrence` is the number that was seen, so that one raised
  again since is not covered.
- `GET /attention?operation_id=<uuid>` -- the active alerts, and failed scans and
  problems with the engagement, most pressing first. Each has a `title`, its
  `context` and `actions`.

## Provenance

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

## Discovery

- `GET|POST /discovery/scopes`, `PATCH|DELETE /discovery/scopes/{id}` -- the
  ranges a scan may contact. Create with `cidr` (at most 4,096 addresses),
  `exclusions`, `network_id` or `label`, and `authorised: true`, which is
  required. Loopback, link-local and multicast ranges are refused, and so is
  anything the engagement does not allow.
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

## Integrations

- `GET|POST /integrations`, `PATCH|DELETE /integrations/{id}`,
  `POST /integrations/{id}/check` (reads the tool now).
- `GET /integrations/files` -- names of the files a connection can use.
- Ligolo-ng `config`: `url`, `username`, `password_file`, `verify_tls`.
  Chisel `config`: `url`, `log_file`, `verify_tls`. A password itself is
  never accepted. See [integrations.md](integrations.md).

## What there is not

Computed routes are not stored; every
answer about routes is worked out when it is asked for.
