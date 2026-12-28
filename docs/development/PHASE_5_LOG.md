# Phase 5 log: infrastructure discovery and tunnel intelligence

## Delivered

- Local interface and routing-table collection, as a backend job or as a
  standalone script whose file is imported.
- Host discovery by TCP connection inside authorised ranges, with progress,
  stop, rate, concurrency and timeout controls.
- Ligolo-ng and Chisel adapters, polled in the background.
- Evidence per source, review, conflicts, merging and staleness.
- A Discovery page, evidence throughout the seven workspaces, and a reworked
  3D topology.

## How it fits together

```
collectors (app/discovery)   \
                               Snapshot -> reconcile -> records, observations, events
adapters (app/integrations)  /  (app/ingest)
```

Collectors and adapters only produce a `Snapshot`: what one source saw, and
which records it would have seen had they been there. They never write.
`app/ingest/reconcile.py` is the only code that turns one into records:

- An observation is keyed by source and by the source's own id for the object,
  so a repeat updates and does not duplicate.
- Records are matched on strong identity only. An address alone never merges
  hosts, because the same address behind two pivots is normal. The interface
  points out possible duplicates and the operator merges them.
- A field in `confirmed_fields` is never overwritten. A different report is
  kept as a conflict for the operator to settle.
- Something its source no longer sees becomes stale, not deleted. Anything
  unseen for 24 hours is stale as well.
- A rejected record stays rejected when it is reported again.

## Decisions worth knowing

- **TCP connections only.** No raw packets and no special rights. A host is
  found if it accepts or refuses a connection. Open ports are stored as
  evidence; no operating system, service or role is inferred.
- **The scope is checked for every connection,** not just at the start, and a
  running scan stops if its scope is changed or switched off.
- **Identical answers from nearly a whole range are discarded** with a warning,
  since a firewall or NAT is probably replying.
- **A routing entry is not reachability.** It is drawn as a thin link and does
  not take part in route analysis.
- **Moving marks on connected tunnels are drawn by us.** `three-forcegraph`
  1.44 can do it, but calls a method that returns nothing in three 0.180 and
  crashes the canvas. The page says the marks show recorded state, not traffic.
- **Graph identity.** Polling changes timestamps constantly. The drawn graph
  leaves them out and reuses its old object if nothing visible changed, so the
  canvas is not rebuilt.

## What has been verified, and how

| | Ligolo-ng | Chisel |
| --- | --- | --- |
| Automated tests with mocked answers | yes | yes |
| Run against the real tool | yes, v0.9.3 on Linux, isolated Docker lab | **no** |
| Tunnel states compared with real traffic | "connected" and "stopped" | no |
| Loss, hang, restart and recovery | real | mocked |
| Wrong credentials and TLS | real | not applicable / untested |

The browser suite uses a simulated Ligolo-ng, not the real one. Chisel's
binary was blocked by Microsoft Defender before it could be checked or run.

## Known limits

- The Chisel adapter has only met mocked answers. The Ligolo-ng one has been
  run against v0.9.3 in a lab. See `docs/integrations.md`.
- Under Docker, "the machine running the backend" is its container. Use the
  collector script for a workstation or pivot.
- Scans start from the backend. Hosts that drop every probed port are not
  found, and only IPv4-sized ranges up to 4,096 addresses are allowed.
- A job does not survive a backend restart; it is marked as failed.
- One backend process is assumed. Two would poll every tool twice.
- No authentication, as before. Ports are bound to 127.0.0.1.
- `ruff` still reports the 19 findings from earlier phases, and none in new
  files.
