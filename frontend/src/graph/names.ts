import type { Host, Network, Tunnel } from "../api/types";

export const shortId = (id: string): string => id.slice(0, 8);

export const hostName = (host: Host | undefined): string =>
  host ? (host.hostname ?? `unnamed ${shortId(host.id)}`) : "unknown host";

export const networkName = (network: Network): string =>
  network.label ? `${network.label} (${network.cidr})` : network.cidr;

export const words = (value: string): string => value.replaceAll("_", " ");

/** What kind of tunnel it is: "chisel socks :1080/tcp". */
export function tunnelKind(tunnel: Tunnel): string {
  const listener = tunnel.listener_port
    ? ` :${tunnel.listener_port}${tunnel.listener_protocol ? `/${tunnel.listener_protocol}` : ""}`
    : "";
  return `${tunnel.technology} ${words(tunnel.tunnel_type)}${listener}`;
}

/** Where it runs: "operator-01 → pivot-01", or "pivot-02 listener" with no target. */
export function tunnelEnds(tunnel: Tunnel, hosts: Map<string, Host>): string {
  const source = hostName(hosts.get(tunnel.source_host_id));
  if (!tunnel.target_host_id) return `${source} listener`;
  return `${source} → ${hostName(hosts.get(tunnel.target_host_id))}`;
}
