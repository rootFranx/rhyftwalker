import type { Dependency, Host, HostRole, Network, NetworkInterface, Operation, OperationEvent, Tunnel, TunnelState } from "../api/types";

const AT = "2026-01-10T09:00:00Z";
const OP = "op-1";

export const host = (id: string, primary_role: HostRole = "pivot", hostname: string | null = id): Host => ({
  id,
  operation_id: OP,
  hostname,
  primary_role,
  evidence_source: "manual",
  created_at: AT,
  updated_at: AT,
});

export const network = (id: string, cidr: string, label: string | null = null): Network => ({
  id,
  operation_id: OP,
  cidr,
  label,
  is_target_scope: false,
  created_at: AT,
  updated_at: AT,
});

export const iface = (id: string, host_id: string, network_id: string | null, ip_address: string): NetworkInterface => ({
  id,
  host_id,
  network_id,
  ip_address,
  interface_name: null,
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
  evidence_source: "chisel log",
  created_at: AT,
  updated_at: AT,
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
  occurred_at: AT,
  ingested_at: AT,
});

/** operator -(t1,t2)-> pivot -(t3)-> db, with t3 depending on t1. */
export function createLab() {
  return {
    operation: { id: OP, name: "Lab", status: "active", scope_definition: {}, created_at: AT } as Operation,
    hosts: [host("operator", "operator"), host("pivot"), host("db", "target")],
    networks: [network("n1", "192.168.1.0/24", "branch A"), network("n2", "192.168.1.0/24", "branch B")],
    interfaces: [iface("i1", "pivot", "n1", "192.168.1.5"), iface("i2", "db", "n2", "192.168.1.5")],
    tunnels: [tunnel("t1", "operator", "pivot"), tunnel("t2", "operator", "pivot", "unknown"), tunnel("t3", "pivot", "db")],
    dependencies: [dependency("d1", "t3", "t1")],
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
