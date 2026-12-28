import type { GraphLink, GraphNode, InfrastructureGraph } from "./model";

/** What can be left out of the drawing. Kept in the URL, so a filtered view can be shared. */
export const FILTERS = [
  {
    title: "Objects",
    options: [
      ["operator", "Operators"],
      ["pivot", "Pivots"],
      ["target", "Targets"],
      ["unidentified", "Hosts of unknown role"],
      ["network", "Networks"],
      ["route", "Routing table links"],
    ],
  },
  {
    title: "Tunnels recorded as",
    options: [
      ["connected", "Connected"],
      ["reachable", "Reachable"],
      ["unknown", "Unknown"],
      ["disconnected", "Disconnected"],
    ],
  },
  {
    title: "Records",
    options: [
      ["discovered", "Discovered, not confirmed"],
      ["stale", "Stale"],
    ],
  },
] as const;

export const parseHidden = (value: string | null): Set<string> => new Set(value?.split(",").filter(Boolean));

export function toggleHidden(hidden: Set<string>, token: string): string {
  const next = new Set(hidden);
  if (!next.delete(token)) next.add(token);
  return [...next].join(",");
}

const untrusted = (item: GraphNode | GraphLink, hidden: Set<string>) =>
  (hidden.has("discovered") && item.discovered) || (hidden.has("stale") && item.stale);

function nodeHidden(node: GraphNode, hidden: Set<string>): boolean {
  if (hidden.has(node.id) || untrusted(node, hidden)) return true;
  if (node.kind === "network") return hidden.has("network");
  if (node.kind === "listener") return false;
  return hidden.has(node.role === "unknown" ? "unidentified" : (node.role ?? "unidentified"));
}

/**
 * Leaves out what the operator hid, and any link that would then end in nothing.
 * Links keep their place in a parallel bundle, so the ones that stay do not move.
 */
export function filterGraph(graph: InfrastructureGraph, hidden: Set<string>): InfrastructureGraph {
  if (hidden.size === 0) return graph;
  let nodes = graph.nodes.filter((node) => !nodeHidden(node, hidden));
  const shown = new Set(nodes.map((node) => node.id));
  const links = graph.links.filter(
    (link) =>
      shown.has(link.source) &&
      shown.has(link.target) &&
      !untrusted(link, hidden) &&
      !(link.kind === "route" && hidden.has("route")) &&
      !(link.state && hidden.has(link.state)),
  );
  // A listener only stands for its tunnel's far end.
  const ends = new Set(links.map((link) => link.target));
  nodes = nodes.filter((node) => node.kind !== "listener" || ends.has(node.id));
  return { nodes, links };
}
