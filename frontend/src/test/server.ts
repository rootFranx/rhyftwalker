import { http, HttpResponse } from "msw";
import { setupServer } from "msw/node";
import type { Alert } from "../api/types";
import { createLab, integration, route, scope } from "./lab";

export const API = "http://127.0.0.1:18080/api/v1";
export let lab = createLab();
/** Every write the interface sent, in order. */
export let writes: { method: string; path: string; body: unknown }[] = [];

/** Every question about a route, in order. */
export let traces: string[] = [];

/** Every search of the event log, in order. */
export let searches: URLSearchParams[] = [];

const encoder = new TextEncoder();
/** The live connections of the page, as the server sees them. */
export const live = {
  /** Where each one asked to continue. */
  asked: [] as (string | null)[],
  open: new Set<ReadableStreamDefaultController<Uint8Array>>(),
  cursor: 2,
  send(kind: string, data: unknown, id?: number) {
    const message = `${id === undefined ? "" : `id: ${id}\n`}event: ${kind}\ndata: ${JSON.stringify(data)}\n\n`;
    this.open.forEach((stream) => stream.enqueue(encoder.encode(message)));
  },
  /** Ends every connection without a word. */
  drop() {
    this.open.forEach((stream) => stream.close());
    this.open.clear();
  },
};

export function resetLab() {
  searches = [];
  live.asked = [];
  live.open.clear();
  live.cursor = 2;
  traces = [];
  lab = createLab();
  writes = [];
}

async function record(request: Request) {
  const body: unknown = await request.json();
  writes.push({ method: request.method, path: new URL(request.url).pathname.replace("/api/v1", ""), body });
  return body as Record<string, unknown>;
}

const found = (wanted: URLSearchParams) =>
  lab.events.filter(
    (item) =>
      (!wanted.get("not_applied") || item.payload.applied === false) &&
      (wanted.getAll("event_type").length === 0 || wanted.getAll("event_type").includes(item.event_type)) &&
      JSON.stringify(item.payload).includes(wanted.get("q") ?? ""),
  );

export const server = setupServer(
  http.get(`${API}/operations`, () => HttpResponse.json([lab.operation])),
  http.get(`${API}/hosts`, () => HttpResponse.json(lab.hosts)),
  http.get(`${API}/networks`, () => HttpResponse.json(lab.networks)),
  http.get(`${API}/network-interfaces`, () => HttpResponse.json(lab.interfaces)),
  http.get(`${API}/tunnels`, () => HttpResponse.json(lab.tunnels)),
  http.get(`${API}/dependencies`, () => HttpResponse.json(lab.dependencies)),
  http.get(`${API}/routing-entries`, () => HttpResponse.json(lab.routes)),
  http.get(`${API}/integrations`, () => HttpResponse.json(lab.integrations)),
  http.get(`${API}/integrations/files`, () => HttpResponse.json(lab.files)),
  http.get(`${API}/discovery/scopes`, () => HttpResponse.json(lab.scopes)),
  http.get(`${API}/discovery/jobs`, () => HttpResponse.json(lab.jobs)),
  http.get(`${API}/observations`, ({ request }) => {
    const id = new URL(request.url).searchParams.get("entity_id");
    return HttpResponse.json(lab.observations.filter((item) => !id || item.entity_id === id));
  }),
  http.get(`${API}/events/stream`, ({ request }) => {
    live.asked.push(new URL(request.url).searchParams.get("after"));
    let own: ReadableStreamDefaultController<Uint8Array>;
    const body = new ReadableStream<Uint8Array>({
      start(stream) {
        own = stream;
        live.open.add(stream);
        stream.enqueue(encoder.encode(`id: ${live.cursor}\nevent: ready\ndata: {"cursor": ${live.cursor}, "reset": false}\n\n`));
      },
      cancel: () => void live.open.delete(own),
    });
    return new HttpResponse(body, { headers: { "Content-Type": "text/event-stream" } });
  }),
  http.get(`${API}/events/count`, ({ request }) => HttpResponse.json({ total: found(new URL(request.url).searchParams).length })),
  http.get(`${API}/events`, ({ request }) => {
    const wanted = new URL(request.url).searchParams;
    searches.push(wanted);
    return HttpResponse.json(found(wanted));
  }),
  http.get(`${API}/notes`, () => HttpResponse.json(lab.notes)),
  http.get(`${API}/operations/:id/layout`, () => HttpResponse.json(lab.arrangement)),
  http.patch(`${API}/operations/:id/layout`, async ({ request }) => HttpResponse.json(Object.assign(lab.arrangement, await record(request)))),
  http.get(`${API}/alerts`, () => HttpResponse.json(lab.alerts)),
  http.get(`${API}/alerts/counts`, () => {
    const active = lab.alerts.filter((item) => item.status === "active");
    const unacknowledged = active.filter((item) => !item.acknowledged_at).length;
    return HttpResponse.json(active.length ? [{ operation_id: "op-1", active: active.length, unacknowledged }] : []);
  }),
  http.post(`${API}/alerts/acknowledge`, async ({ request }) => {
    const { alerts } = (await record(request)) as unknown as { alerts: { id: string }[] };
    const seen = (item: Alert): Alert =>
      alerts.some(({ id }) => id === item.id) ? { ...item, acknowledged_at: item.raised_at, acknowledged_by: "browser" } : item;
    lab.alerts = lab.alerts.map(seen);
    lab.attention = lab.attention.map((item) => ({ ...item, alert: item.alert && seen(item.alert) }));
    return HttpResponse.json([]);
  }),
  http.get(`${API}/attention`, () => HttpResponse.json(lab.attention)),
  http.get(`${API}/operations/:id/scope`, () => HttpResponse.json(lab.scopeReport)),
  http.get(`${API}/operations/:id/scope/check`, ({ request }) => {
    const cidr = new URL(request.url).searchParams.get("cidr")!;
    const outside = lab.operation.included_ranges.length > 0 && !lab.operation.included_ranges.includes(cidr);
    return HttpResponse.json({
      standing: outside ? "outside" : "unstated", window: "unset", allowed: !outside,
      detail: outside ? `${cidr} is outside the ranges included in this engagement.` : null, addresses: outside ? 0 : 254,
    });
  }),
  http.post(`${API}/routing-entries`, async ({ request }) => {
    const created = { ...route("r-new", "operator", null, ""), ...(await record(request)) };
    lab.routes.push(created);
    return HttpResponse.json(created, { status: 201 });
  }),
  http.patch(`${API}/routing-entries/:id`, async ({ request }) => HttpResponse.json(Object.assign(lab.routes[0]!, await record(request)))),
  http.patch(`${API}/tunnels/:id`, async ({ request }) => HttpResponse.json(Object.assign(lab.tunnels[0]!, await record(request)))),
  http.get(`${API}/dependencies/:id/impact`, ({ params }) =>
    HttpResponse.json({ tunnel_id: params.id, impacted_tunnel_ids: params.id === "t1" ? ["t3"] : [] }),
  ),
  http.get(`${API}/routes/reach`, () => {
    const item = (id: string, outcome: string, extra = {}) => ({
      id, outcome, certain: outcome === "reachable", basis: "configured", freshness: "undated", as_of: null, tunnel_ids: [], ports: [], ...extra,
    });
    return HttpResponse.json({
      source: { type: "host", id: "operator", name: "operator" },
      hosts: [
        item("operator", "reachable"),
        item("pivot", "reachable", { tunnel_ids: ["t1"] }),
        item("db", "port_only", { certain: true, tunnel_ids: ["t1"], ports: ["tcp/443"] }),
      ],
      networks: [item("n1", "uncertain", { tunnel_ids: ["t1"] }), item("n2", "unreachable", { basis: null, freshness: null })],
    });
  }),
  http.get(`${API}/routes/trace`, ({ request }) => {
    traces.push(new URL(request.url).searchParams.toString());
    return HttpResponse.json(lab.trace);
  }),
  http.get(`${API}/routes/single-points-of-failure`, () =>
    HttpResponse.json({
      source_host_id: "operator",
      already_unreachable_destination_host_ids: [],
      single_point_of_failure_hosts: [{ host_id: "pivot", affected_destination_host_ids: ["db"] }],
      single_point_of_failure_tunnels: [
        { tunnel_id: "t3", source_host_id: "pivot", target_host_id: "db", affected_destination_host_ids: ["db"] },
      ],
    }),
  ),
  http.get(`${API}/operations/deleted`, () => HttpResponse.json(lab.deleted)),
  http.get(`${API}/operations/:id/contents`, () =>
    HttpResponse.json({ hosts: 3, networks: 2, interfaces: 1, tunnels: 0, dependencies: 0, events: 12 }),
  ),
  http.patch(`${API}/operations/:id`, async ({ request }) => {
    Object.assign(lab.operation, await record(request));
    return HttpResponse.json(lab.operation);
  }),
  http.post(`${API}/operations/:id/delete`, async ({ request }) => {
    await record(request);
    return new HttpResponse(null, { status: 204 });
  }),
  http.post(`${API}/session`, async ({ request }) => {
    const { code } = (await record(request)) as { code: string };
    return code === "good-code"
      ? HttpResponse.json({ token: "new-session" }, { status: 201 })
      : HttpResponse.json({ detail: "This link has expired or was already used." }, { status: 401 });
  }),
  http.post(`${API}/session/activity`, () => new HttpResponse(null, { status: 204 })),
  http.delete(`${API}/session`, () => new HttpResponse(null, { status: 204 })),
  http.get(`${API}/records/:type/:id/removal`, ({ params }) =>
    HttpResponse.json(
      params.id === "db"
        ? { name: "db", also_removes: [], blockers: ["1 tunnel starts or ends here. Remove it first."] }
        : { name: String(params.id), also_removes: [{ type: "interface", id: "i9", name: "10.0.0.9" }], blockers: [] },
    ),
  ),
  http.delete(`${API}/records/:type/:id`, ({ params }) => {
    writes.push({ method: "DELETE", path: `/records/${params.type}/${params.id}`, body: null });
    lab.hosts = lab.hosts.filter((item) => item.id !== params.id);
    return new HttpResponse(null, { status: 204 });
  }),
  http.patch(`${API}/dependencies/:id`, async ({ request }) => HttpResponse.json(Object.assign(lab.dependencies[0]!, await record(request)))),
  http.delete(`${API}/dependencies/:id`, ({ params }) => {
    writes.push({ method: "DELETE", path: `/dependencies/${params.id}`, body: null });
    lab.dependencies = [];
    return new HttpResponse(null, { status: 204 });
  }),
  http.post(`${API}/hosts`, async ({ request }) => {
    const body = await record(request);
    const created = { ...lab.hosts[0], ...body, id: "new-host" };
    lab.hosts.push(created);
    return HttpResponse.json(created, { status: 201 });
  }),
  http.post(`${API}/review`, async ({ request }) => {
    const { action, items } = (await record(request)) as { action: string; items: { id: string }[] };
    const ids = new Set(items.map((item) => item.id));
    for (const list of [lab.hosts, lab.networks, lab.interfaces, lab.tunnels, lab.routes]) {
      for (const item of list) if (ids.has(item.id)) item.review_status = action === "accept" ? "confirmed" : "rejected";
    }
    return HttpResponse.json({ changed: items.length });
  }),
  http.post(`${API}/observations/:id/settle`, async ({ request }) => {
    await record(request);
    lab.observations = lab.observations.map((item) => ({ ...item, conflicts: {} }));
    return HttpResponse.json({});
  }),
  http.post(`${API}/discovery/scopes`, async ({ request }) => {
    const body = await record(request);
    const created = { ...scope("s-new", String(body.cidr), "n1"), exclusions: body.exclusions as string[] };
    lab.scopes.push(created);
    return HttpResponse.json(created, { status: 201 });
  }),
  http.post(`${API}/discovery/jobs/:id/stop`, ({ params }) => {
    writes.push({ method: "POST", path: `/discovery/jobs/${params.id}/stop`, body: null });
    lab.jobs = lab.jobs.map((item) => ({ ...item, stop_requested: true }));
    return HttpResponse.json(lab.jobs[0], { status: 202 });
  }),
  http.post(`${API}/integrations`, async ({ request }) => {
    await record(request);
    lab.integrations.push(integration("g1", "pending"));
    return HttpResponse.json(lab.integrations[0], { status: 201 });
  }),
  http.patch(`${API}/tunnels/:id/state`, async ({ request, params }) => {
    await record(request);
    return HttpResponse.json({
      applied: false,
      reason: "stale_relative_to_current_state",
      tunnel_id: params.id,
      state: "connected",
    });
  }),
);
