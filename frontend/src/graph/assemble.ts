import type { Dependency, Host, Network, NetworkInterface, Provenance, RoutingEntry, Tunnel } from "../api/types";
import type { DependencyGraph, GraphLink, GraphNode, InfrastructureGraph } from "./model";
import { hostName, networkName, routeVia, tunnelEnds, tunnelKind } from "./names";

const trustOf = (record: Provenance) => ({
  discovered: record.review_status === "discovered",
  stale: record.is_stale,
});

export type UnbundledLink = Omit<GraphLink, "parallel">;

/** Numbers the links that share two endpoints so a renderer can fan them out. */
export function bundle(links: UnbundledLink[]): GraphLink[] {
  const groups = new Map<string, UnbundledLink[]>();
  for (const link of links) {
    const key = [link.source, link.target].sort().join("|");
    groups.set(key, [...(groups.get(key) ?? []), link]);
  }
  return [...groups.values()].flatMap((group) =>
    group.map((link, index) => ({
      ...link,
      parallel: { index, count: group.length },
    })),
  );
}

/**
 * Turns recorded objects into a drawable graph. Nodes are keyed by record id,
 * never by hostname or CIDR, so identical ranges behind different pivots
 * remain separate networks. No analysis happens here; that is the backend's job.
 */
export function assembleInfrastructure(input: {
  hosts: Host[];
  networks: Network[];
  interfaces: NetworkInterface[];
  tunnels: Tunnel[];
  routes: RoutingEntry[];
}): InfrastructureGraph {
  const nodes: GraphNode[] = [];
  const links: UnbundledLink[] = [];

  const addresses = new Map<string, string[]>();
  for (const { host_id, ip_address } of input.interfaces) addresses.set(host_id, [...(addresses.get(host_id) ?? []), ip_address]);
  const addressOf = (id: string) => {
    const [first, ...more] = addresses.get(id) ?? [];
    return first && (more.length ? `${first} +${more.length}` : first);
  };

  for (const host of input.hosts) {
    nodes.push({
      id: `host:${host.id}`,
      kind: "host",
      ref: { type: "host", id: host.id },
      label: hostName(host),
      detail: addressOf(host.id),
      role: host.primary_role,
      ...trustOf(host),
    });
  }
  for (const network of input.networks) {
    nodes.push({
      id: `network:${network.id}`,
      kind: "network",
      ref: { type: "network", id: network.id },
      label: networkName(network),
      detail: network.label ? network.cidr : undefined,
      inScope: network.is_target_scope,
      ...trustOf(network),
    });
  }

  // The lists are fetched separately, so one can briefly mention a record
  // another has not loaded yet. Such a link waits for the next refresh.
  const known = new Set(nodes.map((node) => node.id));

  for (const item of input.interfaces) {
    const source = `host:${item.host_id}`;
    const target = `network:${item.network_id}`;
    if (!item.network_id || !known.has(source) || !known.has(target)) continue;
    links.push({
      id: `interface:${item.id}`,
      kind: "membership",
      ref: { type: "interface", id: item.id },
      source,
      target,
      label: item.interface_name ? `${item.ip_address} (${item.interface_name})` : item.ip_address,
      ...trustOf(item),
    });
  }

  for (const tunnel of input.tunnels) {
    const source = `host:${tunnel.source_host_id}`;
    let target = `host:${tunnel.target_host_id}`;
    if (!known.has(source)) continue;
    const common = {
      ref: { type: "tunnel" as const, id: tunnel.id },
      ...trustOf(tunnel),
    };
    if (!tunnel.target_host_id) {
      target = `listener:${tunnel.id}`;
      const port = tunnel.listener_port ? `listener :${tunnel.listener_port}` : "listener";
      nodes.push({ ...common, id: target, kind: "listener", label: port });
    } else if (!known.has(target)) {
      continue;
    }
    links.push({
      ...common,
      id: `tunnel:${tunnel.id}`,
      kind: "tunnel",
      source,
      target,
      label: tunnelKind(tunnel),
      state: tunnel.state,
    });
  }

  // A route to a network the host is already on says nothing the drawing does not.
  const joined = new Set(links.map((link) => `${link.source}|${link.target}`));
  for (const route of input.routes) {
    const source = `host:${route.host_id}`;
    const target = `network:${route.network_id}`;
    if (!route.network_id || !known.has(source) || !known.has(target)) continue;
    if (joined.has(`${source}|${target}`)) continue;
    links.push({
      id: `route:${route.id}`,
      kind: "route",
      ref: { type: "route", id: route.id },
      source,
      target,
      label: routeVia(route),
      ...trustOf(route),
    });
  }

  return { nodes, links: bundle(links) };
}

/** Lays dependencies out in layers: prerequisites first, dependents after. */
export function assembleDependencies(
  tunnels: Tunnel[],
  dependencies: Dependency[],
  hosts: Map<string, Host>,
): DependencyGraph {
  const byId = new Map(tunnels.map((tunnel) => [tunnel.id, tunnel]));
  const valid = dependencies.filter(
    (d) => byId.has(d.dependent_tunnel_id) && byId.has(d.depends_on_tunnel_id),
  );
  const prerequisites = new Map<string, string[]>();
  const linked = new Set<string>();
  for (const d of valid) {
    prerequisites.set(d.dependent_tunnel_id, [
      ...(prerequisites.get(d.dependent_tunnel_id) ?? []),
      d.depends_on_tunnel_id,
    ]);
    linked.add(d.dependent_tunnel_id).add(d.depends_on_tunnel_id);
  }

  // Longest chain of prerequisites. A cycle is legal data, so a tunnel already
  // being visited simply stops the walk.
  const layers = new Map<string, number>();
  const visiting = new Set<string>();
  const layerOf = (id: string): number => {
    const done = layers.get(id);
    if (done !== undefined) return done;
    if (visiting.has(id)) return -1;
    visiting.add(id);
    const layer = 1 + Math.max(-1, ...(prerequisites.get(id) ?? []).map(layerOf));
    visiting.delete(id);
    layers.set(id, layer);
    return layer;
  };

  const orders = new Map<string, number>();
  const columns = new Map<number, string[]>();
  for (const id of linked) {
    const layer = layerOf(id);
    columns.set(layer, [...(columns.get(layer) ?? []), id]);
  }
  for (const layer of [...columns.keys()].sort((a, b) => a - b)) {
    // Sitting near the average of its prerequisites keeps crossings down.
    const pull = (id: string) => {
      const above = (prerequisites.get(id) ?? []).flatMap((p) => orders.get(p) ?? []);
      return above.length ? above.reduce((sum, value) => sum + value, 0) / above.length : 0;
    };
    const ids = columns.get(layer)!;
    ids.sort((a, b) => pull(a) - pull(b) || a.localeCompare(b));
    ids.forEach((id, index) => orders.set(id, index - (ids.length - 1) / 2));
  }

  return {
    nodes: [...linked].map((id) => {
      const tunnel = byId.get(id)!;
      return {
        id: `tunnel:${id}`,
        ref: { type: "tunnel", id },
        label: `${tunnelEnds(tunnel, hosts)}\n${tunnelKind(tunnel)}`,
        state: tunnel.state,
        layer: layers.get(id)!,
        order: orders.get(id)!,
      };
    }),
    links: valid.map((d) => ({
      id: `dependency:${d.id}`,
      source: `tunnel:${d.depends_on_tunnel_id}`,
      target: `tunnel:${d.dependent_tunnel_id}`,
      type: d.dependency_type,
    })),
    unlinkedTunnelIds: tunnels.filter((t) => !linked.has(t.id)).map((t) => t.id),
  };
}
