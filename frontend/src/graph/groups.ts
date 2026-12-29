import { bundle } from "./assemble";
import type { Emphasis } from "./emphasis";
import type { GraphNode, InfrastructureGraph } from "./model";

/** From this many hosts on, those that share the same several networks are drawn on one of them. */
const CROWD = 5;

/**
 * The network each host is drawn on. A host on several joins them, so it stands
 * between them and has none, unless there are so many such hosts that they
 * would hide the networks they join.
 */
export function homesOf(graph: InfrastructureGraph): Map<string, string> {
  const networks = new Map<string, Set<string>>();
  const members = new Map<string, Set<string>>();
  for (const link of graph.links) {
    if (link.kind !== "membership") continue;
    networks.set(link.source, (networks.get(link.source) ?? new Set()).add(link.target));
    members.set(link.target, (members.get(link.target) ?? new Set()).add(link.source));
  }
  const crowds = new Map<string, string[]>();
  const homes = new Map<string, string>();
  for (const [host, on] of networks) {
    if (on.size === 1) homes.set(host, [...on][0]);
    else {
      const key = [...on].sort().join("|");
      crowds.set(key, [...(crowds.get(key) ?? []), host]);
    }
  }
  for (const [key, hosts] of crowds) {
    if (hosts.length < CROWD) continue;
    const size = (id: string) => members.get(id)!.size;
    const home = key.split("|").sort((a, b) => size(b) - size(a) || a.localeCompare(b))[0];
    for (const host of hosts) homes.set(host, home);
  }
  return homes;
}

export interface FoldedGraph {
  graph: InfrastructureGraph;
  /** Where a host that is not drawn has gone: the network that stands for it. */
  within: Map<string, string>;
}

/**
 * Draws a network as one object in place of the hosts on it. Whatever led to one
 * of them leads to the network, and is still its own tunnel or route. The
 * operator's own machine always stays. `homes` is where hosts are when nothing is
 * filtered out, so hiding a link does not take a host out of its network.
 */
export function foldGraph(graph: InfrastructureGraph, folded: Set<string>, homes = homesOf(graph)): FoldedGraph {
  const within = new Map<string, string>();
  if (folded.size === 0) return { graph, within };
  const nodeById = new Map(graph.nodes.map((node) => [node.id, node]));
  for (const [host, network] of homes) {
    if (nodeById.has(host) && folded.has(network) && nodeById.has(network) && nodeById.get(host)?.role !== "operator") within.set(host, network);
  }
  for (const link of graph.links) {
    // A listener stands beside its host, so it goes where that goes.
    const network = within.get(link.source);
    if (network && nodeById.get(link.target)?.kind === "listener") within.set(link.target, network);
  }
  if (within.size === 0) return { graph, within };

  const counts = new Map<string, number>();
  for (const [id, network] of within) {
    if (nodeById.get(id)?.kind === "host") counts.set(network, (counts.get(network) ?? 0) + 1);
  }
  const nodes = graph.nodes
    .filter((node) => !within.has(node.id))
    .map((node): GraphNode => (counts.has(node.id) ? { ...node, folded: counts.get(node.id) } : node));
  const links = graph.links.flatMap((link) => {
    const source = within.get(link.source) ?? link.source;
    const target = within.get(link.target) ?? link.target;
    return source === target ? [] : [{ ...link, source, target }];
  });
  // Two hosts of one network on another would each draw the same line between the two.
  const drawn = new Set<string>();
  const once = links.filter((link) => {
    if (link.kind === "tunnel") return true;
    const key = `${link.kind}|${link.source}|${link.target}`;
    return !drawn.has(key) && Boolean(drawn.add(key));
  });
  return { graph: { nodes, links: bundle(once) }, within };
}

/** What is singled out inside a folded network singles out the network. */
export function foldEmphasis(emphasis: Emphasis | null, within: Map<string, string>): Emphasis | null {
  if (!emphasis || within.size === 0) return emphasis;
  const move = (ids: Set<string>) => new Set([...ids].map((id) => within.get(id) ?? id));
  return { highlighted: move(emphasis.highlighted), critical: move(emphasis.critical), kept: emphasis.kept && move(emphasis.kept), current: emphasis.current && move(emphasis.current) };
}

/** From this many objects on, a topology that was never arranged opens with its larger networks folded. */
const MANY = 400;
const LARGE = 12;

export function foldAtFirst(graph: InfrastructureGraph): string[] {
  if (graph.nodes.length < MANY) return [];
  const sizes = new Map<string, number>();
  for (const network of homesOf(graph).values()) sizes.set(network, (sizes.get(network) ?? 0) + 1);
  return [...sizes].filter(([, size]) => size >= LARGE).map(([id]) => id);
}
