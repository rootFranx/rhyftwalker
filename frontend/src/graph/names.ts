import type { Host, Network, RoutingEntry, Tunnel } from "../api/types";

export const shortId = (id: string): string => id.slice(0, 8);

export const hostName = (host: Host | undefined): string =>
  host ? (host.hostname ?? host.observed_name ?? `unnamed ${shortId(host.id)}`) : "unknown host";

export const networkName = (network: Network): string =>
  network.label ? `${network.label} (${network.cidr})` : network.cidr;

export const words = (value: string): string => value.replaceAll("_", " ");

/** "10.5.0.0/24 via 10.0.0.1 (eth0)" */
export const routeVia = (route: RoutingEntry): string =>
  route.destination + (route.gateway ? ` via ${route.gateway}` : "") + (route.interface_name ? ` (${route.interface_name})` : "");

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

/** A place as the address bar keeps it: a host id, "network:<id>", or what was typed. */
export function placeName(value: string, hosts: Map<string, Host>, networks: Map<string, Network>): string {
  const host = hosts.get(value);
  if (host) return hostName(host);
  const network = networks.get(value.replace(/^network:/, ""));
  return network ? networkName(network) : value;
}
