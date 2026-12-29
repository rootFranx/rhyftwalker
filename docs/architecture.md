# Architecture

RHYFTWALKER runs on one operator's machine, in Docker. It reads what tunnelling
tools and collectors report, keeps it as records with their evidence, and answers
questions about those records. It does not create tunnels or control the tools.

```mermaid
flowchart LR
    browser["Operator's browser"]
    subgraph docker["Docker, on the operator's machine"]
        frontend["Interface<br/>127.0.0.1:4173"]
        backend["Backend<br/>127.0.0.1:18080"]
        maintenance["Maintenance<br/>upgrade, backup, restore"]
        database[("PostgreSQL<br/>no published port")]
    end
    tools["Ligolo-ng API<br/>Chisel health check and log"]
    ranges["Authorised ranges"]
    browser -->|loads| frontend
    browser -->|REST| backend
    backend --> database
    maintenance --> database
    backend -->|reads| tools
    backend -->|TCP connections| ranges
```

## Services

| Service | What it does |
| --- | --- |
| `frontend` | Serves the built React application and nothing else. The browser calls the backend directly |
| `backend` | The FastAPI application: the REST API, discovery jobs, and polling of connected tools |
| `maintenance` | Runs before the backend at every start. Backs up and migrates the database if this version needs it. Also used for backup and restore |
| `postgres` | PostgreSQL 16, on an internal network that only the backend and maintenance share |

One backend process is assumed. A second would poll every tool twice.

## From a source to a record

```mermaid
flowchart LR
    collectors["Collectors<br/>app/discovery"] --> snapshot["Snapshot"]
    adapters["Tool adapters<br/>app/integrations"] --> snapshot
    snapshot --> reconcile["Reconcile<br/>app/ingest"]
    operator["Operator<br/>app/api"] --> records
    reconcile --> records["Records, observations<br/>and event log"]
    records --> analysis["Route and dependency analysis<br/>app/routing, app/intelligence"]
```

Collectors and adapters only produce a snapshot: what one source saw, and which
records it would have seen had they been there. They never write. Reconciling is
the one place where a snapshot becomes records:

- An observation is kept per source, under the source's own id for the object, so
  a repeated report updates it and does not duplicate it.
- Hosts are matched on strong identity only. An address alone never merges two
  hosts, because the same address behind two pivots is normal.
- What an operator confirmed is not overwritten. A report that differs is kept as
  a conflict for the operator to settle.
- What a source no longer sees becomes stale. It is not deleted.
- A rejected record stays rejected when it is reported again.

Every change is written to the event log in the same transaction as the change.
The database refuses to alter events, except when an operation's history is
erased on purpose.

## Analysis

Nothing here sends traffic. Both kinds of analysis work from records and are
computed when asked for; the answers are not stored.

- **Routes.** `app/routing` reads hosts, interfaces, networks, routing entries,
  tunnels and dependencies, and searches for ways from one place to another. Each
  step carries its evidence, its age and its limits. [Route analysis](routing.md)
  describes the model.
- **Dependencies.** `app/intelligence` finds every tunnel that depends on a given
  one, directly or through others.

## Interface

A React application with workspaces for Overview, Topology, Hosts, Tunnels, Route
Intelligence, Dependencies, Events and Discovery.

- `src/api` fetches. `src/graph` turns records into a graph, without React or a
  renderer. `src/render` draws a graph and reports clicks, and knows nothing of
  the API.
- Routes, weak points and impact always come from the backend. The interface
  never works out a route itself.
- The topology is drawn in 3D with WebGL, and in 2D with Cytoscape.js if the
  operator prefers it or the browser has no WebGL.
- Selection and analysis are part of the address, so a view can be reloaded.
- Records are fetched again every 15 seconds. There is no push channel.

## Code

| Path | Contents |
| --- | --- |
| `backend/app/api` | HTTP endpoints |
| `backend/app/core` | Configuration, sign-in, request checks, database access, logging |
| `backend/app/models`, `schemas`, `repositories` | Tables, API types, queries |
| `backend/app/discovery` | Interface collector, TCP host discovery, scope checks |
| `backend/app/integrations` | Ligolo-ng and Chisel adapters, and the poller |
| `backend/app/ingest` | Snapshots, reconciling, review |
| `backend/app/routing` | Route engine |
| `backend/app/graph`, `intelligence` | Tunnel dependencies |
| `backend/app/services` | Tunnel states, removal, archiving and deletion |
| `backend/app/events` | Writing the event log |
| `backend/app/maintenance` | Backup, restore and upgrade |
| `backend/alembic` | Database migrations |
| `backend/tests` | Unit and database tests |
| `backend/routing_validation` | Independent simulator that checks the route engine |
| `backend/benchmarks` | Speed of the route endpoints |
| `frontend/src`, `frontend/e2e` | Interface with its unit tests, and the browser suite |
| `infrastructure/docker` | Compose files for running, testing and the browser suite |
| `scripts` | Closing local folders to other Windows accounts |

Two folders in the project root hold local files that Git ignores: `backups/` for
database backups and `integrations/` for tool passwords and logs.

## Not built

- RHYFTWALKER does not check tunnels itself. A tunnel's state is what a person or
  its tool reported.
- There is no view of an operation at an earlier time, and no simulation of
  changes.
- There are no user accounts. It is made for one operator on one machine.
- The tables `routes` and `route_steps` exist, but nothing uses them.
