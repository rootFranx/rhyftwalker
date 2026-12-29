import type {
  Arrangement,
  Note,
  Alert,
  AttentionItem,
  ScopeReport,
  ExplainedRoute,
  RouteStep,
  RouteTrace,
  DeletedOperation,
  Dependency,
  DiscoveryJob,
  DiscoveryScope,
  Host,
  HostRole,
  Integration,
  Network,
  NetworkInterface,
  Observation,
  Operation,
  OperationEvent,
  Provenance,
  RoutingEntry,
  Tunnel,
  TunnelState,
} from "../api/types";

const AT = "2026-01-10T09:00:00Z";
const OP = "op-1";
const MANUAL: Provenance = {
  evidence_source: "manual",
  review_status: "confirmed",
  confirmed_fields: [],
  last_observed_at: null,
  is_stale: false,
};

export const host = (id: string, primary_role: HostRole = "pivot", hostname: string | null = id): Host => ({
  id,
  operation_id: OP,
  hostname,
  observed_name: null,
  primary_role,
  is_important: false,
  ...MANUAL,
  created_at: AT,
  updated_at: AT,
});

export const network = (id: string, cidr: string, label: string | null = null): Network => ({
  id,
  operation_id: OP,
  cidr,
  label,
  is_target_scope: false,
  ...MANUAL,
  created_at: AT,
  updated_at: AT,
});

export const iface = (id: string, host_id: string, network_id: string | null, ip_address: string): NetworkInterface => ({
  id,
  host_id,
  network_id,
  ip_address,
  interface_name: null,
  mac_address: null,
  ...MANUAL,
  created_at: AT,
  updated_at: AT,
});

export const tunnel = (id: string, source: string, target: string | null, state: TunnelState = "connected"): Tunnel => ({
  id,
  operation_id: OP,
  tunnel_type: "socks",
  technology: "chisel",
  source_host_id: source,
  target_host_id: target,
  state,
  state_updated_at: AT,
  last_verified_at: null,
  listener_port: 1080,
  listener_protocol: "tcp",
  listener_address: "127.0.0.1",
  forwards_to: null,
  ...MANUAL,
  evidence_source: "chisel log",
  created_at: AT,
  updated_at: AT,
});

export const route = (id: string, host_id: string, network_id: string | null, destination: string): RoutingEntry => ({
  id,
  host_id,
  destination,
  gateway: null,
  interface_name: "eth0",
  metric: null,
  network_id,
  tunnel_id: null,
  protocol: null,
  ...MANUAL,
  created_at: AT,
  updated_at: AT,
});

export const observation = (id: string, entity_type: Observation["entity_type"], entity_id: string): Observation => ({
  id,
  entity_type,
  entity_id,
  source_kind: "ligolo",
  source_ref: "g1",
  source_name: "my ligolo",
  data: { fields: {}, details: {} },
  conflicts: {},
  first_observed_at: AT,
  last_observed_at: AT,
  missing_since: null,
});

export const scope = (id: string, cidr: string, network_id: string): DiscoveryScope => ({
  id,
  operation_id: OP,
  cidr,
  exclusions: [],
  network_id,
  enabled: true,
  created_at: AT,
});

export const job = (id: string, status: DiscoveryJob["status"]): DiscoveryJob => ({
  id,
  operation_id: OP,
  kind: "remote",
  status,
  scope_id: "s1",
  settings: { cidr: "192.168.1.0/24" },
  total: 254,
  completed: 100,
  result: {},
  warnings: [],
  error: null,
  stop_requested: false,
  created_at: AT,
  started_at: AT,
  finished_at: null,
});

export const integration = (id: string, status: Integration["status"]): Integration => ({
  id,
  operation_id: OP,
  kind: "ligolo",
  name: "my ligolo",
  host_id: "operator",
  config: { url: "http://127.0.0.1:8080", username: "ligolo", password_file: "ligolo-password", verify_tls: true },
  enabled: true,
  interval_seconds: 15,
  status,
  tool_version: null,
  consecutive_failures: 0,
  last_attempt_at: AT,
  last_success_at: AT,
  last_error: null,
  warnings: [],
  created_at: AT,
});

export const dependency = (id: string, dependent: string, dependsOn: string): Dependency => ({
  id,
  dependent_tunnel_id: dependent,
  depends_on_tunnel_id: dependsOn,
  dependency_type: "routing",
  created_at: AT,
});

export const event = (id: number, event_type: string, payload: Record<string, unknown>): OperationEvent => ({
  id,
  operation_id: OP,
  event_type,
  payload,
  source: "user",
  actor: null,
  entity_type: null,
  entity_id: null,
  occurred_at: AT,
  ingested_at: AT,
});

export const alert = (id: string, extra: Partial<Alert> = {}): Alert => ({
  id,
  operation_id: OP,
  kind: "tunnel_lost",
  subject_type: "tunnel",
  subject_id: "t1",
  status: "active",
  severity: "critical",
  summary: "The tunnel operator → pivot is disconnected.",
  detail: {},
  occurrences: 1,
  first_raised_at: AT,
  raised_at: AT,
  ended_at: null,
  acknowledged_at: null,
  acknowledged_by: null,
  ...extra,
});

/** An active alert the way the attention list shows it. */
export const attention = (of: Alert, extra: Partial<AttentionItem> = {}): AttentionItem => ({
  key: `alert:${of.id}`,
  kind: of.kind,
  severity: of.severity,
  title: of.summary,
  context: [],
  since: of.raised_at,
  subject: { type: of.subject_type, id: of.subject_id, name: "operator → pivot" },
  alert: of,
  actions: [{ label: "Report its state", form: "tunnel-state", page: null, values: { id: of.subject_id } }],
  ...extra,
});

/** operator -(t1,t2)-> pivot -(t3)-> db, with t3 depending on t1. */
export function createLab() {
  return {
    operation: {
      id: OP, name: "Lab", status: "active", scope_definition: {}, client: null, reference: null, description: null,
      starts_on: null, ends_on: null, rules_of_engagement: null, notes: null, included_ranges: [], excluded_ranges: [],
      created_at: AT,
    } as Operation,
    alerts: [] as Alert[],
    attention: [] as AttentionItem[],
    scopeReport: { window: "unset", networks: [], hosts: [], scan_ranges: [] } as ScopeReport,
    hosts: [host("operator", "operator"), host("pivot"), host("db", "target")],
    networks: [network("n1", "192.168.1.0/24", "branch A"), network("n2", "192.168.1.0/24", "branch B")],
    interfaces: [iface("i1", "pivot", "n1", "192.168.1.5"), iface("i2", "db", "n2", "192.168.1.5")],
    tunnels: [tunnel("t1", "operator", "pivot"), tunnel("t2", "operator", "pivot", "unknown"), tunnel("t3", "pivot", "db")],
    dependencies: [dependency("d1", "t3", "t1")],
    routes: [] as RoutingEntry[],
    observations: [] as Observation[],
    scopes: [] as DiscoveryScope[],
    jobs: [] as DiscoveryJob[],
    integrations: [] as Integration[],
    deleted: [] as DeletedOperation[],
    files: ["chisel.log", "ligolo-password"],
    trace: trace(),
    notes: [] as Note[],
    arrangement: { pins: {}, folded: null, camera: null } as Arrangement,
    events: [
      event(2, "tunnel_state_reported", {
        tunnel_id: "t1",
        reported_state: "disconnected",
        reporter: "manual",
        applied: false,
        current_state_at_report_time: "connected",
      }),
      event(1, "host_added", { host_id: "pivot", hostname: "pivot" }),
    ],
  };
}

const step = (kind: RouteStep["kind"], origin: string, to: string, extra: Partial<RouteStep>): RouteStep => {
  const place = (id: string) => ({ type: /^n\d/.test(id) ? ("network" as const) : ("host" as const), id, name: id });
  return {
    kind,
    origin: place(origin),
    to: place(to),
    summary: `${origin} leads to ${to}.`,
    network_id: null,
    tunnel_id: null,
    route_id: null,
    interface_ids: [],
    capability: null,
    tunnel_state: null,
    basis: "configured",
    freshness: "undated",
    as_of: AT,
    evidence: [],
    restrictions: [],
    assumptions: [],
    doubts: [],
    actions: [],
    blocked: null,
    ...extra,
  };
};

export const explained = (key: string, tunnels: string[], extra: Partial<ExplainedRoute> = {}): ExplainedRoute => ({
  key,
  outcome: "reachable",
  basis: "configured",
  freshness: "undated",
  as_of: AT,
  carries: "TCP connections only",
  port: null,
  steps: [
    step("tunnel", "operator", "pivot", {
      tunnel_id: tunnels[0],
      capability: "proxy",
      tunnel_state: "connected",
      restrictions: ["TCP only."],
      evidence: [
        { type: "tunnel", id: tunnels[0], label: `tunnel ${tunnels[0]}`, source: "chisel log", basis: "configured", freshness: "current", as_of: AT },
      ],
    }),
    step("attached", "pivot", "n1", { network_id: "n1", interface_ids: ["i1"] }),
    step("delivery", "n1", "db", { network_id: "n1", interface_ids: ["i2"] }),
  ],
  ...extra,
});

/** operator to db by t1, with t2 beside it out of order. */
export function trace(): RouteTrace {
  const broken = explained("r2", ["t2"], { outcome: "unreachable" });
  broken.steps[0] = {
    ...broken.steps[0],
    blocked: { code: "tunnel_disconnected", message: "The second tunnel is disconnected.", remedy: "Bring it back up.", refs: [], actions: [{ label: "Report its state", form: "tunnel-state", page: null, values: { id: "t2" } }] },
  };
  return {
    source: { type: "host", id: "operator", name: "operator" },
    destination: "host:db",
    port: null,
    protocol: "tcp",
    ambiguous: false,
    detail: null,
    interpretations: [
      {
        label: "db", host_id: "db", network_id: null, address: null, outcome: "reachable",
        summary: "The records give a complete route in 3 steps.", routes: [explained("r1", ["t1"])], unavailable: [broken], reasons: [],
      },
    ],
  };
}
