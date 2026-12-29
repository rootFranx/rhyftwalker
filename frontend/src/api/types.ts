/** Mirrors backend/app/schemas. Checked against the live API by e2e/contract.spec.ts. */

export type HostRole = "operator" | "pivot" | "target" | "unknown";
export type TunnelState = "connected" | "reachable" | "unknown" | "disconnected";
export type TunnelType = "socks" | "port_forward" | "reverse_tunnel" | "other";
export type TunnelTechnology = "ligolo" | "chisel" | "manual" | "simulated";
export type DependencyType = "routing" | "process" | "host_availability";
export type EventSource = "adapter" | "user" | "system";
export type ReviewStatus = "discovered" | "confirmed" | "rejected";
export type RecordType = "host" | "network" | "interface" | "tunnel" | "route";

/** How far a record can be trusted. */
export interface Provenance {
  evidence_source: string;
  review_status: ReviewStatus;
  /** Fields an operator set. No source overwrites them. */
  confirmed_fields: string[];
  /** When an automated source last saw it; null if none ever has. */
  last_observed_at: string | null;
  is_stale: boolean;
}

export interface Operation {
  id: string;
  name: string;
  status: "active" | "archived";
  scope_definition: Record<string, unknown>;
  client: string | null;
  reference: string | null;
  description: string | null;
  /** A date without a time, such as 2026-05-01. */
  starts_on: string | null;
  ends_on: string | null;
  rules_of_engagement: string | null;
  notes: string | null;
  /** What may be scanned at all. Empty limits nothing. */
  included_ranges: string[];
  excluded_ranges: string[];
  created_at: string;
}

/** How a range or address stands to the engagement. */
export type ScopeStanding = "excluded" | "outside" | "partly_outside" | "partly_excluded" | "included" | "unstated";
export type EngagementWindow = "unset" | "before" | "open" | "after";

export interface ScopeItem {
  id: string;
  standing: ScopeStanding;
}

/** Only what is not simply inside the engagement. */
export interface ScopeReport {
  window: EngagementWindow;
  networks: ScopeItem[];
  hosts: ScopeItem[];
  scan_ranges: ScopeItem[];
}

export interface ScopeCheck {
  standing: ScopeStanding;
  window: EngagementWindow;
  allowed: boolean;
  detail: string | null;
  addresses: number;
}

/** The forms the backend may send someone to. */
export type ActionForm =
  | "host"
  | "host-edit"
  | "network-merge"
  | "network-edit"
  | "interface"
  | "interface-edit"
  | "tunnel"
  | "tunnel-edit"
  | "tunnel-state"
  | "route"
  | "route-edit"
  | "integration-edit"
  | "engagement";
export type ActionPage = "overview" | "hosts" | "tunnels" | "routes" | "discovery" | "events";

/** What to do about something: a form with what is known filled in, or a page. */
export interface Action {
  label: string;
  form: ActionForm | null;
  page: ActionPage | null;
  values: Record<string, string | number>;
}

export type AlertKind = "tunnel_lost" | "tool_silent" | "conflict" | "stale" | "host_unreachable";
export type Severity = "critical" | "warning" | "notice";

export interface Alert {
  id: string;
  operation_id: string;
  kind: AlertKind;
  subject_type: string;
  subject_id: string;
  /** Recovered was seen to be well again. Closed only means it is no longer recorded or watched. */
  status: "active" | "recovered" | "closed";
  severity: Severity;
  summary: string;
  detail: Record<string, unknown>;
  occurrences: number;
  first_raised_at: string;
  raised_at: string;
  ended_at: string | null;
  acknowledged_at: string | null;
  acknowledged_by: string | null;
}

export interface AlertCount {
  operation_id: string;
  active: number;
  unacknowledged: number;
}

export interface AttentionItem {
  key: string;
  kind: string;
  severity: Severity;
  title: string;
  context: string[];
  since: string | null;
  subject: { type: string; id: string; name: string } | null;
  alert: Alert | null;
  actions: Action[];
}

/** All that is left of an operation once deleted. */
export interface DeletedOperation {
  operation_id: string;
  name: string | null;
  deleted_at: string;
  deleted_by: string | null;
  history_kept: boolean;
  removed: Record<string, number>;
}

export interface RemovalPreview {
  name: string;
  also_removes: { type: RecordType; id: string; name: string }[];
  /** Notes on it and its parts, which go too. */
  notes: number;
  blockers: string[];
}

export interface Host extends Provenance {
  id: string;
  operation_id: string;
  hostname: string | null;
  /** What a source called it. A label, never an identified hostname. */
  observed_name: string | null;
  primary_role: HostRole;
  /** An alert is raised when no route leads to it any more. */
  is_important: boolean;
  created_at: string;
  updated_at: string;
}

export interface Network extends Provenance {
  id: string;
  operation_id: string;
  cidr: string;
  label: string | null;
  is_target_scope: boolean;
  created_at: string;
  updated_at: string;
}

export interface NetworkInterface extends Provenance {
  id: string;
  host_id: string;
  network_id: string | null;
  ip_address: string;
  interface_name: string | null;
  mac_address: string | null;
  created_at: string;
  updated_at: string;
}

export interface Tunnel extends Provenance {
  id: string;
  operation_id: string;
  tunnel_type: TunnelType;
  technology: TunnelTechnology;
  source_host_id: string;
  target_host_id: string | null;
  state: TunnelState;
  state_updated_at: string | null;
  last_verified_at: string | null;
  listener_port: number | null;
  listener_protocol: string | null;
  listener_address: string | null;
  forwards_to: string | null;
  created_at: string;
  updated_at: string;
}

export interface Dependency {
  id: string;
  dependent_tunnel_id: string;
  depends_on_tunnel_id: string;
  dependency_type: DependencyType;
  created_at: string;
}

export interface OperationEvent {
  id: number;
  operation_id: string;
  event_type: string;
  payload: Record<string, unknown>;
  source: EventSource;
  /** Who asked for it. Null for background work and for events logged before this was kept. */
  actor: string | null;
  entity_type: string | null;
  entity_id: string | null;
  occurred_at: string;
  ingested_at: string;
}

export interface StateReportResult {
  applied: boolean;
  reason: string | null;
  tunnel_id: string;
  state: TunnelState;
}

/** How something is known, strongest first. */
export type Basis = "verified" | "reported" | "configured" | "inferred" | "unknown";
export type Freshness = "current" | "ageing" | "undated" | "stale";
export type Outcome = "reachable" | "uncertain" | "partial" | "port_only" | "unreachable";

export interface RouteRef {
  type: RecordType;
  id: string;
}

export interface RoutePlace {
  type: "host" | "network" | "address";
  id: string | null;
  name: string;
}

interface Standing {
  basis: Basis;
  freshness: Freshness;
  as_of: string | null;
}

export interface RouteEvidence extends RouteRef, Standing {
  label: string;
  source: string;
}

export interface RouteReason {
  code: string;
  message: string;
  remedy: string | null;
  refs: RouteRef[];
  actions: Action[];
}

export interface RouteStep extends Standing {
  kind: "attached" | "tunnel" | "gateway" | "beyond" | "delivery" | "member";
  origin: RoutePlace;
  to: RoutePlace;
  summary: string;
  network_id: string | null;
  tunnel_id: string | null;
  route_id: string | null;
  interface_ids: string[];
  capability: "routed" | "proxy" | "port" | "unstated" | null;
  tunnel_state: TunnelState | null;
  evidence: RouteEvidence[];
  restrictions: string[];
  assumptions: string[];
  doubts: string[];
  /** What would settle the doubts. */
  actions: Action[];
  blocked: RouteReason | null;
}

export interface ExplainedRoute extends Standing {
  key: string;
  outcome: Outcome;
  steps: RouteStep[];
  carries: string;
  port: string | null;
}

export interface Interpretation {
  label: string;
  host_id: string | null;
  network_id: string | null;
  address: string | null;
  outcome: Outcome;
  summary: string;
  routes: ExplainedRoute[];
  unavailable: ExplainedRoute[];
  reasons: RouteReason[];
}

export interface RouteTrace {
  source: RoutePlace;
  destination: string;
  port: number | null;
  protocol: "tcp" | "udp";
  ambiguous: boolean;
  detail: string | null;
  interpretations: Interpretation[];
}

export interface ReachItem {
  id: string;
  outcome: Outcome;
  /** False when something on the way is in doubt. A single port says it nowhere else. */
  certain: boolean;
  basis: Basis | null;
  freshness: Freshness | null;
  as_of: string | null;
  tunnel_ids: string[];
  ports: string[];
}

export interface RouteReach {
  source: RoutePlace;
  hosts: ReachItem[];
  networks: ReachItem[];
}

export interface SinglePointsOfFailure {
  source_host_id: string;
  already_unreachable_destination_host_ids: string[];
  single_point_of_failure_hosts: { host_id: string; affected_destination_host_ids: string[] }[];
  single_point_of_failure_tunnels: {
    tunnel_id: string;
    source_host_id: string;
    target_host_id: string;
    affected_destination_host_ids: string[];
  }[];
}

export interface DependencyImpact {
  tunnel_id: string;
  impacted_tunnel_ids: string[];
}

export interface RoutingEntry extends Provenance {
  id: string;
  host_id: string;
  destination: string;
  gateway: string | null;
  interface_name: string | null;
  metric: number | null;
  network_id: string | null;
  tunnel_id: string | null;
  /** Set when nothing else gets through this way. */
  protocol: "tcp" | "udp" | null;
  created_at: string;
  updated_at: string;
}

export interface Conflict {
  recorded: string | number | null;
  reported: string | number;
  dismissed: boolean;
}

/** What one source last said about one record. */
export interface Observation {
  id: string;
  entity_type: RecordType;
  entity_id: string;
  source_kind: "discovery" | "ligolo" | "chisel";
  source_ref: string;
  source_name: string;
  data: { fields?: Record<string, unknown>; details?: Record<string, unknown> };
  conflicts: Record<string, Conflict>;
  first_observed_at: string;
  last_observed_at: string;
  missing_since: string | null;
}

export interface DiscoveryScope {
  id: string;
  operation_id: string;
  cidr: string;
  exclusions: string[];
  network_id: string;
  enabled: boolean;
  created_at: string;
}

export type JobStatus = "queued" | "running" | "completed" | "failed" | "stopped";

export interface DiscoveryJob {
  id: string;
  operation_id: string;
  kind: "local" | "remote" | "import";
  status: JobStatus;
  scope_id: string | null;
  settings: Record<string, unknown>;
  total: number;
  completed: number;
  result: Record<string, number>;
  warnings: string[];
  error: string | null;
  stop_requested: boolean;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
}

export type IntegrationStatus = "pending" | "online" | "failing" | "offline" | "disabled";

export interface Integration {
  id: string;
  operation_id: string;
  kind: "ligolo" | "chisel";
  name: string;
  host_id: string;
  config: Record<string, string | boolean>;
  enabled: boolean;
  interval_seconds: number;
  status: IntegrationStatus;
  tool_version: string | null;
  consecutive_failures: number;
  last_attempt_at: string | null;
  last_success_at: string | null;
  last_error: string | null;
  warnings: string[];
  created_at: string;
}

/** How the topology of an operation was arranged. */
export interface Arrangement {
  pins: Record<string, { x: number; z: number }>;
  /** Null until the operator folded or unfolded anything. */
  folded: string[] | null;
  camera: { position: [number, number, number]; target: [number, number, number] } | null;
}

/** What an operator wrote about a record. */
export interface Note {
  id: string;
  operation_id: string;
  entity_type: RecordType;
  entity_id: string;
  body: string;
  author: string | null;
  created_at: string;
  edited_at: string | null;
}
