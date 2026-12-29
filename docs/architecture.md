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
    browser -->|REST, live events| backend
    backend --> database
    maintenance --> database
    backend -->|reads| tools
    backend -->|TCP connections| ranges
```

## Services

| Service | What it does |
| --- | --- |
| `frontend` | Serves the built React application and nothing else. The browser calls the backend directly |
| `backend` | The FastAPI application: the REST API, live events, discovery jobs, alerts, and polling of connected tools |
| `maintenance` | Runs before the backend at every start. Backs up and migrates the database if this version needs it. Also used for backup and restore |
| `postgres` | PostgreSQL 16, on an internal network that only the backend and maintenance share |

One backend process is assumed. A second would poll every tool twice and look
for alerts twice.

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

## Live changes and alerts

```mermaid
flowchart LR
    change["Any change"] --> log["Event log"]
    log --> watcher["Alert watcher<br/>app/alerts"]
    watcher -->|"raised, recovered"| log
    log --> feed["Feed<br/>app/events/feed.py"]
    feed -->|server-sent events| page["Every open page"]
```

- **The event log is the only source of live changes.** The feed reads it about
  twice a second for each open page. Where a number is missing it stops until every
  transaction that could still fill it has ended, so a page that continues after
  the last number it saw misses nothing. A transaction that stays open after
  writing to the log therefore delays the feed until it ends. Others do not.
- **An event only says that something changed.** The page then reads its records
  again, so there is one way records reach it, live or not.
- **If the connection is lost,** the page says so, reads its records every 10
  seconds, and continues after the last event once it can connect again. While
  live it still reads them once a minute, because records also grow old. A hidden
  page gives up its connection, since browsers allow only six to one address.
- **The watcher** looks at an operation when something in it was logged, and at the
  others in between, about every 30 seconds. For each kind of trouble with each record there is at
  most one alert, which is raised, recovers and is raised again. It finds trouble,
  finds that all is well, or cannot tell. If it cannot tell, the alert stays as it
  was and says so.

## Analysis

Nothing here sends traffic. Both kinds of analysis work from records and are
computed when asked for; the answers are not stored.

- **Routes.** `app/routing` reads hosts, interfaces, networks, routing entries,
  tunnels and dependencies, and searches for ways from one place to another. Each
  step carries its evidence, its age and its limits. [Route analysis](routing.md)
  describes the model.
- **Dependencies.** `app/intelligence` finds every tunnel that depends on a given
  one, directly or through others.

- **Reports and exports.** `app/reporting` reads the records once and writes them as
  JSON, CSV or a page. Routes and weak points in a report come from the same engine
  as those on the screen. What is left out is taken out of the data before anything
  is written, and never only hidden.

## Interface

A React application with workspaces for Overview, Topology, Hosts, Tunnels, Route
Intelligence, Dependencies, Events, Discovery and Report.

- `src/api` fetches. `src/graph` turns records into a graph, without React or a
  renderer. `src/render` draws a graph and reports clicks, and knows nothing of
  the API.
- Routes, weak points and impact always come from the backend. The interface
  never works out a route itself.
- Where things are drawn follows from the records alone: how many steps something is
  from the operator, and which network it is on. There is no simulation, so the same
  records always give the same picture, and 3D and 2D share it. What the operator
  dragged, folded or turned is stored with the operation.
- The topology is drawn in 3D with WebGL, using three.js directly, and in 2D with Cytoscape.js if the
  operator prefers it or the browser has no WebGL.
- Selection and analysis are part of the address, so a view can be reloaded.
- Every page of an operation shares one live connection, one list of alerts and one
  way to open a form. Advice from the backend names a form and its values, and the
  interface opens it.

## Code

| Path | Contents |
| --- | --- |
| `backend/app/api` | HTTP endpoints |
| `backend/app/core` | Configuration, sign-in, request checks, database access, logging |
| `backend/app/models`, `schemas`, `repositories` | Tables, API types, queries |
| `backend/app/discovery` | Interface collector, TCP host discovery, scope and engagement checks |
| `backend/app/alerts` | Finding what is wrong, the life of an alert, Needs attention |
| `backend/app/integrations` | Ligolo-ng and Chisel adapters, and the poller |
| `backend/app/ingest` | Snapshots, reconciling, review |
| `backend/app/routing` | Route engine |
| `backend/app/graph`, `intelligence` | Tunnel dependencies |
| `backend/app/services` | Tunnel states, engagement, removal, archiving and deletion |
| `backend/app/reporting` | The engagement report, JSON and CSV |
| `backend/app/events` | Writing the event log, searching it, and the live feed |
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
