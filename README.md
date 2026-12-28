# RHYFTWALKER

Network pivoting intelligence & operations platform for authorized
red-team engagements and isolated lab exercises. See
`docs/architecture/architecture-review.md` for the Phase 0 architecture
review, `docs/api/endpoints.md` for the full current API reference, and
`docs/development/PHASE_1_LOG.md` / `PHASE_2_LOG.md` / `PHASE_3_LOG.md`
for what each phase actually delivered (and what it could not verify in
its build environment).

## Status

Phase 3 of 10 implemented (Stages 3.0-3.3), locally verified: **55
tests passed, 1 non-blocking warning** (see
`docs/development/PHASE_3_LOG.md`). What that means concretely:

- **Working:** the full data model, CRUD for operations/hosts/tunnels/
  dependencies, the deterministic tunnel-state rule, shortest-path and
  reachability analysis (Phase 2), plus alternative paths,
  single-point-of-failure detection, and transitive dependency-impact
  analysis (Phase 3) -- see `docs/api/endpoints.md` for every endpoint.
- **Not yet implemented** -- not partially done, not stubbed, simply
  absent: authentication/authorization on any endpoint; live Ligolo-ng
  or Chisel adapters (Phase 5; only Manual/Simulated-style direct API
  calls exist today); tunnel health monitoring or the WebSocket
  endpoint (Phase 6); the Operation Time Machine (Phase 7); What-if
  Simulation (Phase 8); any topology or route UI on the frontend (Phase
  4) -- the frontend is still the Phase 2 placeholder shell plus an
  unused API-client stub. The `Route`/`RouteStep` tables exist in the
  schema but nothing persists to them; every route-intelligence
  endpoint computes on demand.

## Quick start (Docker Compose)

```bash
cp .env.example .env
docker compose -f infrastructure/docker/docker-compose.yml up --build
```

- Backend health check: http://localhost:18080/api/v1/health
- Backend interactive docs: http://localhost:18080/docs
- Frontend: http://localhost:4173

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
#    postgres-test database -- expect 66 passed, 1 non-blocking warning
#    (the 55 from Phase 3 plus 11 for the test-database guard)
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

# 5. Tear down (keeps the postgres volume; add -v to also wipe data)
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
npm install
npm run dev
```
