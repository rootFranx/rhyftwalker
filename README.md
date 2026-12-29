# RHYFTWALKER

RHYFTWALKER maps the pivot infrastructure of an authorised red-team engagement:
hosts, networks, tunnels and their dependencies. It analyses what routes the
recorded evidence supports and explains why a route is blocked or uncertain.

It observes and records. It does not create tunnels, control the tools that do, or
exploit anything.

![A route from the operator through two pivots to a server, highlighted in the topology and explained step by step](docs/images/topology.png)

*Screenshots show the running application with made-up records. The scan below is of
test containers.*

## Capabilities

- **Inventory:** hosts, interfaces, networks, routing entries, tunnels and
  dependencies, reported by tools or recorded by hand, each with its source, its age
  and its review status.
- **Engagement:** client, dates, rules of engagement, and included and excluded
  ranges. Scans outside them are refused by the backend.
- **Discovery:** interface collection, and TCP host discovery inside ranges the
  operator has authorised.
- **Tunnel intelligence:** tunnel state read from Ligolo-ng and Chisel, or recorded
  by hand.
- **Route analysis:** which hosts and networks can be reached, through what, and
  how certain that is. Advice on a missing or doubtful step opens the form that
  settles it.
- **Failure analysis:** single points of failure, and what else goes down with a
  tunnel.
- **Alerts:** lost tunnels, silent tools, conflicting and out-of-date records, and
  important hosts no route leads to any more. Each stays one alert until it is over.
- **Operator notes:** on any record, shown beside the evidence and never mixed with it.
- **Report and export:** an engagement report as one HTML page, and JSON and CSV of the
  records. What is sensitive can be left out.
- **History:** an append-only log of every change, with who made it and the values
  before and after. All of it can be searched.

## Interactive topology

The topology shows hosts, networks and tunnels in 3D, with a 2D view for browsers
without WebGL. Selecting a route, a weak point or the impact of a tunnel highlights
it. Parallel tunnels between two hosts are separate links, and two networks that
use the same address range stay two networks.

Networks are plates with their hosts on them, ordered by how many steps they are from
the operator. A network can be folded into one object, anything can be dragged to where
it is wanted, and the arrangement and the view are kept with the operation. A route can
be walked one step at a time.

It shows recorded state and not live traffic, and only moves when something was recorded
or asked for, or an alert has not been acknowledged. Recorded changes appear by themselves,
normally within two seconds. The header says when they do not.

## Network discovery

![An authorised range with one address excluded, the scan settings, and a finished scan](docs/images/discovery.png)

- **On a machine:** a standalone script reads interfaces and the routing table of a
  workstation or pivot. It contacts nothing, and its output is imported.
- **On a network:** ordinary TCP connections to ranges the operator has explicitly
  authorised, up to 4,096 addresses each, with exclusions and a limit on
  connections per second. This and the engagement are checked for every connection.

What is found waits for review before it counts as confirmed. Open ports are kept
as evidence; operating systems and roles are not guessed.

## Tunnel intelligence and integrations

Integrations are read-only.

| Source | How it is read | Verification |
| --- | --- | --- |
| Ligolo-ng 0.8 or later | The API of its proxy: agents, interfaces, routes, listeners | Run against the real v0.9.3 proxy and agents on Linux, in an isolated lab |
| Chisel 1.12 or later | Its health check and server log | Mocked responses only. **Not verified against a real server** |
| Any other tunnel | Recorded by hand | |

A reported state and a state confirmed by the tool itself are kept apart. If a tool
stops answering, its tunnels become unknown, not disconnected. Setup and limits are
in [docs/integrations.md](docs/integrations.md).

## Network-aware route analysis

![A route in four steps, each with its limits and the record it rests on](docs/images/route-analysis.png)

Routes are worked out from interfaces, networks, routing tables and tunnels. Each
tunnel is limited to what it can carry: a SOCKS proxy gives TCP connections from its
far end, a port forward gives one port, and a Ligolo-ng tunnel carries only what is
routed into it.

| Result | Meaning |
| --- | --- |
| Route recorded | Every step is on record, and nothing recorded speaks against it |
| Uncertain | A step is out of date, inferred, or depends on a tunnel not known to be up |
| Part of it | Only part of the network is covered |
| Single port | Only the listed forwarded ports get there |
| No route | With the reasons: what is down, missing, misdirected or not recorded |

A route is a conclusion from the records and not a test. Nothing is sent to check
it, and firewalls, address translation and missing return routes are not modelled.
The model and its limits are in [docs/routing.md](docs/routing.md).

## Engagement report

![The report's drawing of the network, with numbered tunnels](docs/images/report.png)

The report has the scope, a summary, a drawing of the network, every record, the
important routes with the evidence for each step, single points of failure, open issues,
a timeline and what could not be verified. Each statement is marked as observed, entered
by hand, inferred or not verified. It is one file that loads nothing and runs nothing;
print it from the browser for a PDF.

The client, notes, names of people, MAC addresses, raw evidence and the history can each
be left out. Addresses and file names of connected tools are never included.

## Architecture

```mermaid
flowchart LR
    browser["Operator's browser"]
    subgraph docker["Docker, on the operator's machine"]
        frontend["Interface<br/>React"]
        backend["Backend<br/>FastAPI"]
        maintenance["Maintenance<br/>upgrade and backup"]
        database[("PostgreSQL")]
    end
    tools["Ligolo-ng, Chisel"]
    ranges["Authorised ranges"]
    browser --> frontend
    browser --> backend
    backend --> database
    maintenance --> database
    backend -->|reads| tools
    backend -->|TCP connections| ranges
```

Collectors and tool adapters report what they saw; one component reconciles those
reports with what is already recorded, and keeps conflicts for the operator to
settle. More in [docs/architecture.md](docs/architecture.md).

| Folder | Contents |
| --- | --- |
| `backend/` | API, discovery, integrations, route engine, migrations and their tests |
| `frontend/` | Interface, its unit tests and the browser suite |
| `infrastructure/` | Docker Compose files for running and testing |
| `docs/` | Documentation |
| `scripts/` | Protecting local folders on Windows |
| `backups/`, `integrations/` | Local files that Git ignores: database backups, tool passwords and logs |

## Quick start

Needs Docker with Compose 2.24 or later. Run the commands from the project folder.

1. Copy the example settings, then open the copy and set a database password of 32
   or more random letters and digits. Nothing starts without one.

   ```bash
   cp infrastructure/docker/.env.example infrastructure/docker/.env
   ```

2. Close the folders with local data to other accounts on the machine. On Windows:

   ```powershell
   powershell -ExecutionPolicy Bypass -File scripts/protect-folders.ps1
   ```

   On Linux, where backups also need this to be written:

   ```bash
   sudo chown 10001 backups && sudo chmod 750 backups
   chmod 600 infrastructure/docker/.env
   ```

   Tool passwords need [one more step](docs/operations.md#who-can-open-the-folders) on Linux.

3. Build and start it. This also creates the database.

   ```bash
   docker compose -f infrastructure/docker/docker-compose.yml up -d --build --wait
   ```

4. Print a sign-in link, and open it within 10 minutes. It works once.

   ```bash
   docker compose -f infrastructure/docker/docker-compose.yml exec backend rhyftwalker link
   ```

The interface is at `http://127.0.0.1:4173` and the API at `http://127.0.0.1:18080`.
Use `127.0.0.1` and not `localhost`; [docs/security.md](docs/security.md) says why.

To stop it, run the following. Do not add `-v`, which would delete the database.

```bash
docker compose -f infrastructure/docker/docker-compose.yml down
```

Backups, restoring and upgrades are described in
[docs/operations.md](docs/operations.md).

## Security model and authorised use

Use RHYFTWALKER only on systems you have written permission to assess. Authorising a
range in the application is a safeguard against mistakes. It does not replace that
permission.

- It is made for one operator on one machine. There are no user accounts.
- The interface and the API listen on `127.0.0.1` only. The database has no
  published port.
- Access needs a one-time link or a token, both created on the command line.
  Requests from other web pages and other local ports are refused.
- The database and the backups are not encrypted. Use full disk encryption.

What is protected, what has been tested and what is not covered is set out in
[docs/security.md](docs/security.md), together with how to
[report a vulnerability](docs/security.md#reporting-a-vulnerability).

## Known limitations

- The Chisel integration has only been tested with mocked responses.
- Routes are conclusions from records. Firewalls, address translation and return
  routes are not modelled, and no result has been compared with real network traffic.
- RHYFTWALKER does not test tunnels itself. It repeats what a tool or a person reported.
- The browser suite runs in Chromium only. Firefox and Safari have not been tested.
- Nobody else has done a penetration test of it.

## Testing and validation

Every suite runs in Docker with its own in-memory database, on a network that the
real database is not part of.

| Suite | What it checks |
| --- | --- |
| Backend | API, access control, discovery, reconciling, routing, migrations, backup and restore, against PostgreSQL |
| Route validation | The route engine against an independent packet simulator, on random networks |
| Interface | Components and graph logic |
| Browser | The production build in Chromium, including attacks from hostile pages |

```bash
# Backend, then types and lint
docker compose -f infrastructure/docker/docker-compose.test.yml run --rm --build tests
docker compose -f infrastructure/docker/docker-compose.test.yml run --rm tests sh -c "mypy app routing_validation && ruff check ."

# Route validation, 1 to 2 minutes
docker compose -f infrastructure/docker/docker-compose.test.yml run --rm --no-deps tests python -m routing_validation

# Interface: types, lint and unit tests
docker build --target source -t rhyftwalker-frontend-source frontend
docker run --rm rhyftwalker-frontend-source sh -c "npm run typecheck && npm run lint && npm test"

# Browser
docker compose -f infrastructure/docker/docker-compose.e2e.yml build
docker compose -f infrastructure/docker/docker-compose.e2e.yml run --rm playwright
docker compose -f infrastructure/docker/docker-compose.e2e.yml down
```

The route engine has not been compared with real network traffic. See
[docs/routing-validation.md](docs/routing-validation.md) for what the simulator does
and does not show.

## Documentation

- [Architecture](docs/architecture.md)
- [Operations](docs/operations.md): installing, backups, restoring, upgrading
- [Integrations](docs/integrations.md): connecting Ligolo-ng and Chisel
- [Route analysis](docs/routing.md) and
  [its validation](docs/routing-validation.md)
- [API reference](docs/api.md)
- [Security](docs/security.md)
- [Design decisions](docs/design-decisions.md)
- [Development](docs/development.md): running without Docker, dependencies, test
  database

## Licence

Copyright 2026 rootFranx. Licensed under the [Apache License 2.0](LICENSE).

This covers RHYFTWALKER itself. The libraries, fonts and container images it is built
with are not part of this repository, belong to their authors and keep their own
licences. Most are MIT, BSD or Apache-2.0; among the others are psycopg (LGPL-3.0),
certifi (MPL-2.0) and the IBM Plex fonts (OFL-1.1).
