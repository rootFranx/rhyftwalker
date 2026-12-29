import type { HostRole, TunnelState } from "../../api/types";
import { toneOf, type Emphasis } from "../../graph/emphasis";
import type { Layout } from "../../graph/layout";
import type { EntityRef, GraphNode, InfrastructureGraph } from "../../graph/model";
import type { CanvasEdge, CanvasNode } from "../../render/GraphCanvas2D";
import { labelOf, labelPriority } from "../../render/naming";
import { INFERNO, STATE_COLOR } from "../../render/palette";

const ROLE_SHAPE: Record<HostRole, CanvasNode["shape"]> = {
  operator: "diamond",
  pivot: "hexagon",
  target: "rectangle",
  unknown: "ellipse",
};

/** Blood at low strength over black. */
const NETWORK_FILL = "#26040A";

export const STATE_LINE: Record<TunnelState, CanvasEdge["line"]> = {
  connected: "solid",
  reachable: "solid",
  unknown: "dashed",
  disconnected: "dotted",
};

function shapeOf(node: GraphNode): CanvasNode["shape"] {
  if (node.kind === "listener") return "triangle";
  return ROLE_SHAPE[node.role ?? "unknown"];
}

/** Pixels for one unit of the shared layout, so that names fit between neighbours. */
export const SCALE = 3.1;

/** The same places as in 3D, seen from above. */
export function toCanvas2D(
  graph: InfrastructureGraph,
  layout: Layout,
  pinned: Set<string>,
  selection: EntityRef | null,
  emphasis: Emphasis | null,
): { nodes: CanvasNode[]; edges: CanvasEdge[] } {
  const members = new Map<string, string[]>();
  const drawn = new Set(graph.nodes.map((node) => node.id));
  const carry = (id: string, other: string) => members.set(id, [...(members.get(id) ?? []), other]);
  for (const [host, network] of layout.homes) if (drawn.has(host)) carry(network, host);
  for (const link of graph.links) {
    if (!link.target.startsWith("listener:")) continue;
    carry(link.source, link.target);
    const home = layout.homes.get(link.source);
    if (home) carry(home, link.target);
  }

  const nodes = graph.nodes.flatMap((node): CanvasNode[] => {
    const at = layout.places.get(node.id)!;
    const tone = toneOf(node, selection, emphasis);
    const common = { ref: node.ref, tone, position: { x: at.x * SCALE, y: at.z * SCALE } };
    const text = { label: labelOf(node).name, detail: labelOf(node).detail, priority: labelPriority(node, tone), pinned: pinned.has(node.id) };
    if (node.kind === "network") {
      const side = 2 * layout.radius.get(node.id)! * SCALE;
      const ground: CanvasNode = {
        ...common, ...text, id: `ground:${node.id}`, ground: true,
        color: INFERNO.crimson, shape: "ellipse", size: { width: side, height: side },
        fill: node.discovered ? INFERNO.void : NETWORK_FILL, broken: node.stale, double: node.inScope,
      };
      const hub: CanvasNode = {
        ...common, id: node.id, label: "", carries: [ground.id, ...(members.get(node.id) ?? [])],
        color: INFERNO.crimson, shape: node.folded ? "hexagon" : "ellipse",
        size: node.folded ? { width: 46, height: 40 } : { width: 16, height: 16 },
        fill: node.folded ? INFERNO.blood : NETWORK_FILL, double: Boolean(node.folded),
      };
      return [ground, hub];
    }
    const side = node.kind === "listener" ? 14 : 26;
    return [
      {
        ...common, ...text, id: node.id, carries: members.get(node.id),
        color: node.role === "operator" ? INFERNO.ember : INFERNO.ivory,
        shape: shapeOf(node), size: { width: side, height: side },
        fill: node.discovered || node.stale ? INFERNO.surface : INFERNO.ivory, broken: node.stale,
      },
    ];
  });

  const edges = graph.links.map(
    (link): CanvasEdge => ({
      id: link.id,
      ref: link.ref,
      source: link.source,
      // From elsewhere it ends at the edge of the network, not across the hosts on it.
      target: link.kind === "membership" && layout.homes.get(link.source) !== link.target ? `ground:${link.target}` : link.target,
      label: link.label,
      tone: toneOf(link, selection, emphasis),
      color: link.state ? STATE_COLOR[link.state] : INFERNO.blood,
      line: link.state ? STATE_LINE[link.state] : link.kind === "route" ? "dotted" : "solid",
      directed: link.kind !== "membership",
    }),
  );
  return { nodes, edges };
}
