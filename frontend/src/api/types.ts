/** Mirrors backend/app/schemas. Checked against the live API by e2e/contract.spec.ts. */

export type HostRole = "operator" | "pivot" | "target" | "unknown";
export type TunnelState = "connected" | "reachable" | "unknown" | "disconnected";
export type TunnelType = "socks" | "port_forward" | "reverse_tunnel" | "other";
export type TunnelTechnology = "ligolo" | "chisel" | "manual" | "simulated";
export type DependencyType = "routing" | "process" | "host_availability";
export type EventSource = "adapter" | "user" | "system";

export interface Operation {
  id: string;
  name: string;
  status: "active" | "archived";
  scope_definition: Record<string, unknown>;
  created_at: string;
}

export interface Host {
  id: string;
  operation_id: string;
  hostname: string | null;
  primary_role: HostRole;
  evidence_source: string;
  created_at: string;
  updated_at: string;
}

export interface Network {
  id: string;
  operation_id: string;
  cidr: string;
  label: string | null;
  is_target_scope: boolean;
  created_at: string;
  updated_at: string;
}

export interface NetworkInterface {
  id: string;
  host_id: string;
  network_id: string | null;
  ip_address: string;
  interface_name: string | null;
  created_at: string;
  updated_at: string;
}

export interface Tunnel {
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
  evidence_source: string;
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
  occurred_at: string;
  ingested_at: string;
}

export interface StateReportResult {
  applied: boolean;
  reason: string | null;
  tunnel_id: string;
  state: TunnelState;
}

export interface RouteHop {
  source_host_id: string;
  target_host_id: string;
  tunnel_id: string;
  state: TunnelState;
  cost: number;
}

export interface RouteAlternative {
  nodes: string[];
  hops: RouteHop[];
  total_cost: number;
}

export interface RouteAlternatives {
  reachable: boolean;
  detail: string | null;
  alternatives: RouteAlternative[];
}

export interface Reachability {
  source_host_id: string;
  reachable_host_ids: string[];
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
