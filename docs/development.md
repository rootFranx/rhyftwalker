# Development

The application and every test suite run in Docker; the commands for the suites
are in the [README](../README.md#testing-and-validation). This page is about
everything else.

## Test databases

The database tests create and drop every table, so they only run against
`RHYFTWALKER_TEST_DATABASE_URL`. They stop before changing anything if it is
unset, names the development database, or its name does not end in `_test`. There
is no fallback; see `backend/tests/db_safety.py`.

Each suite has its own Compose project with an in-memory database, on a network
the development database is not part of.

## Browser suite

It has two stages. The 2,000-host tests (`large-topology` in the report) start once
all others are done and run one at a time, because without a graphics card they
take most of the processor and would delay the tests of live updates. If another
test fails they do not run, and the report says so. To run only them, add
`npx playwright test --project=large-topology --no-deps` to the command.

Its screenshots are left in `frontend/test-results/shots`, which Git ignores. The
pictures in `docs/images` were taken in the same environment, with made-up
records. Never replace them with a view of a real engagement.

## Dependencies

Backend packages are pinned with hashes in `backend/requirements*.txt`, written
by `backend/lock.py`, which also checks them for known vulnerabilities. The
interface is pinned by `package-lock.json`, and every base image by digest.

## Running without Docker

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
pytest                     # needs Linux with iproute2; elsewhere use Docker
```

Interface:

```bash
cd frontend
cp .env.example .env
npm ci
npm run dev
```

The development server runs on another port, which the API refuses until told.
Uncomment the two lines for it in `backend/.env` before starting the backend.
It only listens on 127.0.0.1. Leave it that way and do not start it with `--host`:
it is a development tool without the protections of the built interface.

Set `RHYFTWALKER_API_DOCS=true` for interactive API documentation at `/docs`.
