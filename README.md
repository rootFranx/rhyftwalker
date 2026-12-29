# RHYFTWALKER

Network pivoting intelligence & operations platform for authorized
red-team engagements and isolated lab exercises. See
`docs/architecture/architecture-review.md` for the Phase 0 architecture
review, `docs/api/endpoints.md` for the full current API reference,
`docs/integrations.md` for connecting Ligolo-ng and Chisel,
`docs/routing.md` for how routes are worked out and how far to trust them, and
`docs/development/PHASE_1_LOG.md` through `PHASE_5_LOG.md` for what each phase actually delivered (and what it could not verify in
its build environment).

## Status

Phase 5 of 10 implemented. What that means concretely:

- **Working:** the full data model; recording and correcting operations,
  hosts, networks, interfaces, tunnels and dependencies; the
  deterministic tunnel-state rule; route, reachability,
  single-point-of-failure and dependency-impact analysis; and a frontend
  with seven workspaces over them: Overview, Topology (3D, with a 2D view
  for browsers without WebGL), Hosts, Tunnels, Route Intelligence,
  Dependencies and Events. See `docs/development/PHASE_4_LOG.md`.
- **Discovery:** interface and routing-table collection from the backend's
  machine or, with a standalone script, any other; TCP host discovery inside
  ranges you authorise; review of everything found before it counts as
  confirmed; and evidence kept per source. See
  `docs/development/PHASE_5_LOG.md`.
- **Route intelligence:** routes between hosts and networks through
  interfaces, routing tables and tunnels, limited to what each tunnel can
  carry; overlapping ranges kept apart; every step with its evidence; and the
  reason when there is no route. Worked out from records, not tested on the
  network. See `docs/routing.md`.
- **Tool adapters:** the Ligolo-ng adapter has been run against the real
  v0.9.3 proxy and agents in an isolated lab. The Chisel adapter has only been
  tested with mocked replies and is not verified against a real server. See `docs/integrations.md`.
- **Protection and upkeep:** sign-in by one-time link, archiving, deletion and
  removal with a kept history, and backups that are proved to restore. See
  `docs/security.md` and `docs/operations.md`.
- **Not yet implemented** -- absent, not stubbed: independent tunnel health
  checks and WebSocket updates (Phase 6), so every tunnel state is what a
  person or its tool reported and the interface polls every 15 seconds; the
  Operation Time Machine (Phase 7); What-if Simulation (Phase 8). The
  `Route`/`RouteStep` tables exist but nothing persists to them.

## Quick start

Needs Docker with Compose 2.24 or later.

First choose a password for the database. Copy the example, then open the copy
and put 32 or more random letters and digits after the `=`. Without one, nothing
starts. Git ignores the copy.

```bash
cp infrastructure/docker/.env.example infrastructure/docker/.env
```

```bash
docker compose -f infrastructure/docker/docker-compose.yml up -d --build --wait
docker compose -f infrastructure/docker/docker-compose.yml exec backend rhyftwalker link
```

Open the link the second command prints. It signs that browser in and works
once. The database is created, or backed up and upgraded, by the first command.

- Interface: http://127.0.0.1:4173
- API: http://127.0.0.1:18080 (18080 because Windows reserves 8000 on some
  machines)

Use `127.0.0.1`, not `localhost`; `docs/security.md` says why.

On Windows, close `backups/`, `integrations/` and that `.env` to other accounts on
the machine. Once is enough:

```powershell
powershell -ExecutionPolicy Bypass -File scripts/protect-folders.ps1
```

To stop, leave out `-v`, which would delete the database:

```bash
docker compose -f infrastructure/docker/docker-compose.yml down
```

Backup, restore, upgrades, scripts and troubleshooting: `docs/operations.md`.

## Tests

Every suite runs in its own Compose project with an in-memory database, on a
network the development database is not part of.

```bash
# Backend: 752 tests, then types and lint
docker compose -f infrastructure/docker/docker-compose.test.yml run --rm --build tests
docker compose -f infrastructure/docker/docker-compose.test.yml run --rm tests sh -c "mypy app routing_validation && ruff check ."

# Route engine against an independent simulator, 1 to 2 minutes: docs/routing-validation.md
docker compose -f infrastructure/docker/docker-compose.test.yml run --rm --no-deps tests python -m routing_validation

# Interface: types, lint, unit tests
docker build --target source -t rhyftwalker-frontend-source frontend
docker run --rm rhyftwalker-frontend-source sh -c "npm run typecheck && npm run lint && npm test"

# Browser, against the production build
docker compose -f infrastructure/docker/docker-compose.e2e.yml build
docker compose -f infrastructure/docker/docker-compose.e2e.yml run --rm playwright
docker compose -f infrastructure/docker/docker-compose.e2e.yml down
```

The database tests create and drop every table, so they only run against
`RHYFTWALKER_TEST_DATABASE_URL`. They stop before changing anything if it is
unset, names the development database, or its name does not end in `_test`.
There is no fallback; see `backend/tests/db_safety.py`.

Screenshots from the browser suite are left in `frontend/test-results/shots`.

## Dependencies

Backend packages are pinned with hashes in `backend/requirements*.txt`, written
by `backend/lock.py`, which also checks them for known vulnerabilities. The
interface is pinned by `package-lock.json`, and every base image by digest.

## Local development without Docker

Needs Python 3.12 or later, Node 22 or later and a PostgreSQL 16 server.
Backups, and so upgrades of a database that is in use, also need PostgreSQL's
`pg_dump` and `pg_restore` 16 on the PATH.

Backend, in a virtual environment:
```bash
cd backend
pip install -e ".[dev]"
cp ../.env.example .env    # put in the database password; see the comments
createdb rhyftwalker       # once
createdb rhyftwalker_test  # once; pytest drops every table in this database
rhyftwalker upgrade
uvicorn app.main:app --reload --port 18080
```

In a second terminal, in the same folder and environment:
```bash
rhyftwalker link
pytest                     # needs Linux with iproute2; elsewhere use Docker, above
```

Frontend:
```bash
cd frontend
cp .env.example .env
npm ci
npm run dev
```

The development server runs on another port, which the API refuses until told.
Uncomment the two lines for it in `backend/.env` before starting the backend.
Set `RHYFTWALKER_API_DOCS=true` for interactive documentation at `/docs`.
