# Phase 4 log: operational platform

## Delivered

- **Backend:** networks and interfaces, corrections to every record,
  tunnel timestamps, operation-wide dependency reads, event paging, and
  checks that keep operations isolated from each other. No model or
  migration changed.
- **Frontend:** seven workspaces, a 3D topology with a 2D equivalent, and
  forms to record, correct and report on everything the API accepts.

## How the frontend is put together

`src/api` fetches. `src/graph` turns records into a graph with no React and
no renderer, keeping each record's own id. Highlights (`emphasis.ts`) are
built only from the backend's route, failure and impact answers; the
frontend never works out a route itself. `src/render` draws a graph and
reports clicks, knowing nothing about the API. Selection and analysis live
in the URL, so any view can be reloaded or shared.

## Decisions worth knowing

- **Identical ranges stay separate networks.** Nothing is merged by CIDR.
- **Parallel tunnels stay separate links,** each on its own arc.
- **Lists have a fixed order.** They had none, so PostgreSQL could move a
  tunnel whenever its state was reported, swapping arcs and list rows.
- **`three-forcegraph` 1.44's `d3ReheatSimulation()` throws.**
  `TopologyCanvas3D.tsx` works around it; without that, curved links vanish
  whenever something is selected.
- **Cytoscape's `cose` springs only pull.** A longer `idealEdgeLength`
  brings nodes closer, so parallel links are loosened with
  `edgeElasticity` instead.

## Known limits

- No authentication. Ports are bound to 127.0.0.1 for that reason.
- No deletion, and a network's range cannot be edited.
- States are reported by people. Nothing probes a tunnel, so
  `last_verified_at` is always empty and the interface says "never probed".
- Updates arrive by polling every 15 seconds.
- Networks and interfaces have no evidence source in the data model.
- `ruff` reports 19 findings in files from earlier phases, mostly forward
  references in the models.
