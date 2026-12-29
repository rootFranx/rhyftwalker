import type * as Api from "../src/api/types";
import { API, expect, test } from "./lab";

const PROVENANCE = ["evidence_source", "review_status", "confirmed_fields", "last_observed_at", "is_stale"] as const;

/** Fails to compile if a key is not in the type, and fails to run if it is not in the response. */
const keys = <T>(...names: (keyof T & string)[]) => [...names].sort();

test("the running backend returns exactly the fields the interface expects", async ({ lab, request }) => {
  const get = async (path: string) => {
    const response = await request.get(`${API}${path}`);
    expect(response.status(), path).toBe(200);
    return response.json();
  };
  const fields = (value: object) => Object.keys(value).sort();
  const q = `operation_id=${lab.op}`;
  const route = `${q}&source_host_id=${lab.hosts.operator}`;

  expect(fields(await get(`/operations/${lab.op}`))).toEqual(
    keys<Api.Operation>(
      "id", "name", "status", "scope_definition", "client", "reference", "description", "starts_on", "ends_on",
      "rules_of_engagement", "notes", "included_ranges", "excluded_ranges", "created_at",
    ),
  );
  expect(fields((await get(`/hosts?${q}`))[0])).toEqual(
    keys<Api.Host>("id", "operation_id", "hostname", "observed_name", "primary_role", "is_important", ...PROVENANCE, "created_at", "updated_at"),
  );
  expect(fields((await get(`/networks?${q}`))[0])).toEqual(
    keys<Api.Network>("id", "operation_id", "cidr", "label", "is_target_scope", ...PROVENANCE, "created_at", "updated_at"),
  );
  expect(fields((await get(`/network-interfaces?${q}`))[0])).toEqual(
    keys<Api.NetworkInterface>("id", "host_id", "network_id", "ip_address", "interface_name", "mac_address", ...PROVENANCE, "created_at", "updated_at"),
  );
  expect(fields((await get(`/tunnels?${q}`))[0])).toEqual(
    keys<Api.Tunnel>(
      "id", "operation_id", "tunnel_type", "technology", "source_host_id", "target_host_id", "state",
      "state_updated_at", "last_verified_at", "listener_port", "listener_protocol", "listener_address", "forwards_to", ...PROVENANCE,
      "created_at", "updated_at",
    ),
  );
  expect(fields((await get(`/dependencies?${q}`))[0])).toEqual(
    keys<Api.Dependency>("id", "dependent_tunnel_id", "depends_on_tunnel_id", "dependency_type", "created_at"),
  );
  expect(fields((await get(`/events?${q}`))[0])).toEqual(
    keys<Api.OperationEvent>("id", "operation_id", "event_type", "payload", "source", "actor", "entity_type", "entity_id", "occurred_at", "ingested_at"),
  );
  expect(fields(await get(`/records/host/${lab.hosts.dc}/removal`))).toEqual(
    keys<Api.RemovalPreview>("name", "also_removes", "blockers", "notes"),
  );
  expect(fields(await get(`/dependencies/${lab.tunnels.chisel}/impact`))).toEqual(
    keys<Api.DependencyImpact>("tunnel_id", "impacted_tunnel_ids"),
  );
  const reach = await get(`/routes/reach?${q}&source=host:${lab.hosts.operator}`);
  expect(fields(reach)).toEqual(keys<Api.RouteReach>("source", "hosts", "networks"));
  expect(fields(reach.hosts[0])).toEqual(
    keys<Api.ReachItem>("id", "outcome", "certain", "basis", "freshness", "as_of", "tunnel_ids", "ports"),
  );
  const trace = await get(`/routes/trace?${q}&source=host:${lab.hosts.operator}&destination=host:${lab.hosts.files}`);
  expect(fields(trace)).toEqual(
    keys<Api.RouteTrace>("source", "destination", "port", "protocol", "ambiguous", "detail", "interpretations"),
  );
  const [meaning] = trace.interpretations;
  expect(fields(meaning)).toEqual(
    keys<Api.Interpretation>(
      "label", "host_id", "network_id", "address", "outcome", "summary", "routes", "unavailable", "reasons",
    ),
  );
  expect(fields(meaning.routes[0])).toEqual(
    keys<Api.ExplainedRoute>("key", "outcome", "steps", "basis", "freshness", "as_of", "carries", "port"),
  );
  const step = meaning.routes[0].steps[0];
  expect(fields(step)).toEqual(
    keys<Api.RouteStep>(
      "kind", "origin", "to", "summary", "network_id", "tunnel_id", "route_id", "interface_ids", "capability",
      "tunnel_state", "basis", "freshness", "as_of", "evidence", "restrictions", "assumptions", "doubts", "blocked", "actions",
    ),
  );
  expect(fields(step.to)).toEqual(keys<Api.RoutePlace>("type", "id", "name"));
  expect(fields(step.evidence[0])).toEqual(
    keys<Api.RouteEvidence>("type", "id", "label", "source", "basis", "freshness", "as_of"),
  );
  const blocked = meaning.unavailable[0].steps.find((item: Api.RouteStep) => item.blocked).blocked;
  expect(fields(blocked)).toEqual(keys<Api.RouteReason>("code", "message", "remedy", "refs", "actions"));
  expect(fields(blocked.actions[0])).toEqual(keys<Api.Action>("label", "form", "page", "values"));
  const spof = await get(`/routes/single-points-of-failure?${route}&destination_host_ids=${lab.hosts.dc}`);
  expect(fields(spof)).toEqual(
    keys<Api.SinglePointsOfFailure>(
      "source_host_id", "already_unreachable_destination_host_ids",
      "single_point_of_failure_hosts", "single_point_of_failure_tunnels",
    ),
  );
});

test("discovery and integration answers have exactly the fields the interface expects", async ({ lab, request }) => {
  const call = async (path: string, data?: object) => {
    const response = data ? await request.post(`${API}${path}`, { data }) : await request.get(`${API}${path}`);
    expect(response.ok(), `${path}: ${await response.text()}`).toBe(true);
    return response.json();
  };
  const fields = (value: object) => Object.keys(value).sort();
  const scope = await call("/discovery/scopes", { operation_id: lab.op, cidr: "10.10.0.0/30", network_id: lab.networks.dmz, authorised: true });
  expect(fields(scope)).toEqual(
    keys<Api.DiscoveryScope>("id", "operation_id", "cidr", "exclusions", "network_id", "enabled", "created_at"),
  );
  const report = {
    format: "rhyftwalker-interfaces/1",
    collected_at: new Date().toISOString(),
    platform: "Linux",
    machine_id: "suite-kali",
    hostname: "kali",
    interfaces: [{ name: "eth0", mac: "00:1b:21:00:00:01", addresses: ["10.90.0.5/24"] }],
    routes: [{ destination: "0.0.0.0/0", gateway: "10.90.0.1", interface: "eth0", metric: 100 }],
  };
  const job = await call("/discovery/imports", { operation_id: lab.op, report });
  expect(fields(job)).toEqual(
    keys<Api.DiscoveryJob>(
      "id", "operation_id", "kind", "status", "scope_id", "settings", "total", "completed", "result", "warnings",
      "error", "stop_requested", "created_at", "started_at", "finished_at",
    ),
  );
  expect(fields((await call(`/routing-entries?operation_id=${lab.op}`))[0])).toEqual(
    keys<Api.RoutingEntry>(
      "id", "host_id", "destination", "gateway", "interface_name", "metric", "network_id", "tunnel_id", "protocol",
      ...PROVENANCE, "created_at", "updated_at",
    ),
  );
  expect(fields((await call(`/observations?operation_id=${lab.op}`))[0])).toEqual(
    keys<Api.Observation>(
      "id", "entity_type", "entity_id", "source_kind", "source_ref", "source_name", "data", "conflicts",
      "first_observed_at", "last_observed_at", "missing_since",
    ),
  );
  const integration = await call("/integrations", {
    operation_id: lab.op, kind: "chisel", name: "c", host_id: lab.hosts.operator,
    config: { url: "http://simulated-ligolo:1", log_file: "chisel.log" },
  });
  expect(fields(integration)).toEqual(
    keys<Api.Integration>(
      "id", "operation_id", "kind", "name", "host_id", "config", "enabled", "interval_seconds", "status",
      "tool_version", "consecutive_failures", "last_attempt_at", "last_success_at", "last_error", "warnings", "created_at",
    ),
  );
});

test("notes and the arrangement have exactly the fields the interface expects", async ({ lab, request }) => {
  const fields = (value: object) => Object.keys(value).sort();
  const made = await request.post(`${API}/notes`, { data: { entity_type: "host", entity_id: lab.hosts.db, body: "Owned by finance" } });
  expect(fields(await made.json())).toEqual(
    keys<Api.Note>("id", "operation_id", "entity_type", "entity_id", "body", "author", "created_at", "edited_at"),
  );
  const layout = await request.get(`${API}/operations/${lab.op}/layout`);
  expect(fields(await layout.json())).toEqual(keys<Api.Arrangement>("pins", "folded", "camera"));
});

test("alerts, attention and scope have exactly the fields the interface expects", async ({ lab, request }) => {
  const get = async (path: string) => (await request.get(`${API}${path}`)).json();
  const fields = (value: object) => Object.keys(value).sort();
  const q = `operation_id=${lab.op}`;
  await expect.poll(async () => (await get(`/alerts?${q}`)).length).toBeGreaterThan(0);
  const [alert] = await get(`/alerts?${q}`);
  expect(fields(alert)).toEqual(
    keys<Api.Alert>(
      "id", "operation_id", "kind", "subject_type", "subject_id", "status", "severity", "summary", "detail", "occurrences",
      "first_raised_at", "raised_at", "ended_at", "acknowledged_at", "acknowledged_by",
    ),
  );
  const counts = (await get("/alerts/counts")).find((item: Api.AlertCount) => item.operation_id === lab.op);
  expect(fields(counts)).toEqual(keys<Api.AlertCount>("operation_id", "active", "unacknowledged"));
  const item = (await get(`/attention?${q}`)).find((entry: Api.AttentionItem) => entry.subject);
  expect(fields(item)).toEqual(
    keys<Api.AttentionItem>("key", "kind", "severity", "title", "context", "since", "subject", "alert", "actions"),
  );
  expect(fields(item.subject)).toEqual(["id", "name", "type"]);
  expect(fields(await get(`/events/count?${q}`))).toEqual(["total"]);

  await request.patch(`${API}/operations/${lab.op}`, { data: { included_ranges: ["10.10.0.0/24"] } });
  const report = await get(`/operations/${lab.op}/scope`);
  expect(fields(report)).toEqual(keys<Api.ScopeReport>("window", "networks", "hosts", "scan_ranges"));
  expect(fields(report.networks[0])).toEqual(keys<Api.ScopeItem>("id", "standing"));
  expect(fields(await get(`/operations/${lab.op}/scope/check?cidr=10.10.0.0/30`))).toEqual(
    keys<Api.ScopeCheck>("standing", "window", "allowed", "detail", "addresses"),
  );
});
