# RHYFTWALKER

Network pivoting intelligence & operations platform for authorized
red-team engagements and isolated lab exercises. See
`docs/architecture/architecture-review.md` for the Phase 0 architecture
review, `docs/api/endpoints.md` for the full current API reference,
`docs/integrations.md` for connecting Ligolo-ng and Chisel, and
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
- **Tool adapters:** the Ligolo-ng adapter has been run against the real
  v0.9.3 proxy and agents in an isolated lab. The Chisel adapter has only been
  tested with mocked replies and is not verified against a real server. See `docs/integrations.md`.
- **Not yet implemented** -- absent, not stubbed: authentication on any
  endpoint; independent tunnel health checks and WebSocket updates
  (Phase 6), so every tunnel state is what a person or its tool reported
  and the interface polls every 15 seconds; the
  Operation Time Machine (Phase 7); What-if Simulation (Phase 8). Records
  can be corrected, rejected or merged but not deleted. The `Route`/`RouteStep` tables exist
  but nothing persists to them.

## Quick start (Docker Compose)

```bash
cp .env.example .env
docker compose -f infrastructure/docker/docker-compose.yml up --build
```

- Backend health check: http://localhost:18080/api/v1/health
- Backend interactive docs: http://localhost:18080/docs
- Frontend: http://localhost:4173

On a new database, and after every upgrade, apply the migrations before
opening the frontend (step 2 below). Every port is published on 127.0.0.1 only, because the API
has no authentication.

**Note the backend port is 18080, not 8000** -- changed to work around
a Windows host port-reservation conflict. Uvicorn still listens on 8000
*inside* the container; only the published host port moved. Keep this
mapping (`infrastructure/docker/docker-compose.yml`); do not revert it.

## Rebuild, migrate, test, verify (exact commands)

Run these in order after `docker compose ... up --build` has the
services healthy:

```bash
# 1. Rebuild images after a code change (skip if nothing changed since
#    the last `up --build`)
docker compose -f infrastructure/docker/docker-compose.yml build

# 2. Apply the database migration
docker compose -f infrastructure/docker/docker-compose.yml exec backend alembic upgrade head

# 3. Run the test suite (unit + integration) against the separate
#    postgres-test database -- expect 199 passed, 1 non-blocking warning
docker compose -f infrastructure/docker/docker-compose.yml up -d --wait postgres-test
docker compose -f infrastructure/docker/docker-compose.yml exec backend pytest -v

# 4. Verify the API by hand
curl http://localhost:18080/api/v1/health

curl -X POST http://localhost:18080/api/v1/operations \
  -H "Content-Type: application/json" \
  -d '{"name": "Smoke Test Operation"}'
# -> copy the returned "id" into OPERATION_ID below

curl -X POST http://localhost:18080/api/v1/hosts \
  -H "Content-Type: application/json" \
  -d '{"operation_id": "<OPERATION_ID>", "hostname": "operator-01", "primary_role": "operator"}'

curl "http://localhost:18080/api/v1/hosts?operation_id=<OPERATION_ID>"

# Full endpoint reference, including the Phase 3 intelligence
# endpoints (alternative paths, single points of failure, dependency
# impact), is in docs/api/endpoints.md -- for example:
curl "http://localhost:18080/api/v1/routes/alternatives?operation_id=<OPERATION_ID>&source_host_id=<SOURCE_HOST_ID>&destination_host_id=<DEST_HOST_ID>&k=5"

# 5. Tear down. Never add -v: that deletes the database.
docker compose -f infrastructure/docker/docker-compose.yml down
```

If step 3 fails on anything not already called out in
`docs/development/PHASE_2_LOG.md` or `PHASE_3_LOG.md`, that is new
information this sandbox-built scaffold could not have caught -- share
the failure and it gets fixed directly.

### Test database isolation

The database tests create and drop every table, so they only run against
`RHYFTWALKER_TEST_DATABASE_URL`, never `RHYFTWALKER_DATABASE_URL`. Docker
Compose sets it to the `postgres-test` service, which has its own server,
credentials and in-memory storage. The database tests stop with an error,
before changing anything, if that variable is unset, if it names the same
database as the development URL, or if its database name does not end in
`_test`. There is no fallback; see `backend/tests/db_safety.py`.

## Frontend checks

With Node 22:

```bash
cd frontend
npm ci
npm run typecheck
npm run lint
npm test
npm run build
```

The browser suite runs the production build in Chromium against a complete
throwaway stack: its own Compose project, network and in-memory database,
so it cannot reach development data.

```bash
docker compose -f infrastructure/docker/docker-compose.e2e.yml build
docker compose -f infrastructure/docker/docker-compose.e2e.yml run --rm playwright
docker compose -f infrastructure/docker/docker-compose.e2e.yml down
```

Screenshots of each workspace are left in `frontend/test-results/shots`.

## Local development without Docker

Backend:
```bash
cd backend
pip install -e ".[dev]"
cp ../.env.example .env   # edit both database URLs to point at a local Postgres
createdb rhyftwalker_test # once; pytest drops every table in this database
alembic upgrade head
uvicorn app.main:app --reload
pytest
```

Frontend:
```bash
cd frontend
cp .env.example .env
npm ci
npm run dev
```
