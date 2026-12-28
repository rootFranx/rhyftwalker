# Phase 1 — Architecture, Repository Structure, Technical Design

Logged per the nine-step methodology in the master vision document.

## 1. Objective
Establish the scaffold every later phase builds on: directory structure,
dependency management, containerization, database-connection plumbing,
and a test harness — with zero business logic, per Section 15 of the
Phase 0 architecture review (business logic begins in Phase 2).

## 2. Dependencies
None. This is the first implementation phase.

## 3. Implementation decisions
- Python dependency management via a single `pyproject.toml`
  (`pip install -e ".[dev]"`), not Poetry — one fewer tool to maintain,
  per "avoid unnecessary libraries."
- SQLAlchemy connection string and all runtime config flow through one
  `pydantic-settings` `Settings` object (`RHYFTWALKER_*` env vars), read
  by both the app and `alembic/env.py`, so the two can never drift.
- Alembic is wired (`alembic.ini`, `env.py`) but `target_metadata` is
  `None` and `versions/` is empty: there are no SQLAlchemy models yet to
  generate a migration from. The first real migration is a Phase 2
  deliverable, not faked here.
- Every `app/<domain>/__init__.py` (models, schemas, repositories,
  services, graph, intelligence, adapters, monitoring, simulation,
  snapshots, events) exists as an empty package with a docstring stating
  what it will hold and which phase delivers it — so the structure is
  real and importable, without pretending any domain logic exists yet.
- Frontend: Vite + React 18 + TypeScript + Tailwind + Cytoscape.js, one
  shell `App.tsx` that renders a placeholder; feature folders
  (topology, routes, monitoring, simulation, history, operations) exist
  as empty directories (`.gitkeep`) awaiting Phase 4.

## 4. Implementation
Done — see the repository tree. Backend: FastAPI app factory
(`app/main.py`) with one real endpoint, `/api/v1/health`. Frontend: a
Vite app that builds to a placeholder screen. Docker: separate
Dockerfiles for backend/frontend plus a `docker-compose.yml` wiring
them to a Postgres 16 service with a health check gate.

## 5–6. Tests, and what was actually run
One real backend test exists: `tests/test_health.py`, asserting the app
boots and `/api/v1/health` returns `{"status": "ok", ...}`.

**Important limitation, stated plainly rather than glossed over:** the
sandbox this phase was built in has Python 3.12 and NetworkX
pre-installed, but no network access and no Docker daemon. FastAPI,
SQLAlchemy, Alembic, pytest and httpx could not be installed here, so
`pytest` was **not actually executed** in this environment. What *was*
verified here:
- Every `.py` file compiles cleanly (`python3 -m py_compile`) — no
  syntax errors.
- `docker-compose.yml` parses as valid YAML, and `package.json` /
  `tsconfig.json` parse as valid JSON (all checked directly in this
  sandbox).
- `tailwind.config.js` and `postcss.config.js` pass `node --check`
  (syntax only — Node is available here, but `npm install` is not, so
  no package actually resolves against them yet).

What still needs verification on a machine with network/Docker access
(flagged, not hidden): `docker compose -f infrastructure/docker/docker-compose.yml up --build`
boots all three services, and `pytest` passes inside the backend
container.

## 7. Code quality
`ruff` and `mypy --strict` are configured in `pyproject.toml`; `eslint`
is wired in `package.json`. Neither linter has been run here for the
same no-network reason as above — flagged as a to-do for first real
`docker compose build`, not claimed as done.

## 8. Documentation
This file, plus inline module docstrings stating what each empty
package will hold and which phase fills it in.

## 9. Remaining limitations
- No business logic anywhere yet, by design — this phase is scaffold
  only.
- The Ligolo-ng/Chisel adapters, the graph engine, and every other
  module remain unimplemented placeholdersin name only (empty packages
  with a docstring), never imported by anything that would make them
  look functional.
- `docker compose up`, `pytest`, `ruff`, `mypy` and `npm run build` are
  all written correctly but **unexecuted** in this environment due to
  the lack of network/Docker access; they must be run once in an
  environment that has them, before Phase 2 work is trusted to build on
  top of a working container stack.
