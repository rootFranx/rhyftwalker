import type { Dependency, Host, Network, NetworkInterface, Tunnel } from "../api/types";
import type { DependencyGraph, GraphLink, GraphNode, InfrastructureGraph } from "./model";
import { hostName, networkName, tunnelEnds, tunnelKind } from "./names";

type UnbundledLink = Omit<GraphLink, "parallel">;

/** Numbers the links that share two endpoints so a renderer can fan them out. */
function bundle(links: UnbundledLink[]): GraphLink[] {
  const groups = new Map<string, UnbundledLink[]>();
  for (const link of links) {
    const key = [link.source, link.target].sort().join("|");
    groups.set(key, [...(groups.get(key) ?? []), link]);
  }
  return [...groups.values()].flatMap((group) =>
    group.map((link, index) => ({
      ...link,
      parallel: { index, count: group.length, reversed: link.source > link.target },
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
}): InfrastructureGraph {
  const nodes: GraphNode[] = [];
  const links: UnbundledLink[] = [];

  for (const host of input.hosts) {
    nodes.push({
      id: `host:${host.id}`,
      kind: "host",
      ref: { type: "host", id: host.id },
      label: hostName(host),
      role: host.primary_role,
      evidenceSource: host.evidence_source,
      createdAt: host.created_at,
      updatedAt: host.updated_at,
    });
  }
  for (const network of input.networks) {
    nodes.push({
      id: `network:${network.id}`,
      kind: "network",
      ref: { type: "network", id: network.id },
      label: networkName(network),
      inScope: network.is_target_scope,
      evidenceSource: null,
      createdAt: network.created_at,
      updatedAt: network.updated_at,
    });
  }

  // The five lists are fetched separately, so one can briefly mention a record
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
      evidenceSource: null,
      createdAt: item.created_at,
      updatedAt: item.updated_at,
    });
  }

  for (const tunnel of input.tunnels) {
    const source = `host:${tunnel.source_host_id}`;
    let target = `host:${tunnel.target_host_id}`;
    if (!known.has(source)) continue;
    const common = {
      ref: { type: "tunnel" as const, id: tunnel.id },
      evidenceSource: tunnel.evidence_source,
      createdAt: tunnel.created_at,
      updatedAt: tunnel.updated_at,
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
      stateUpdatedAt: tunnel.state_updated_at,
      lastVerifiedAt: tunnel.last_verified_at,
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
