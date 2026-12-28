import type { HostRole, TunnelState } from "../../api/types";
import { toneOf, type Emphasis } from "../../graph/emphasis";
import type { EntityRef, GraphNode, InfrastructureGraph } from "../../graph/model";
import type { CanvasEdge, CanvasNode } from "../../render/GraphCanvas2D";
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
  if (node.kind === "network") return "ellipse";
  if (node.kind === "listener") return "triangle";
  return ROLE_SHAPE[node.role ?? "unknown"];
}

export function toCanvas2D(
  graph: InfrastructureGraph,
  selection: EntityRef | null,
  emphasis: Emphasis | null,
): { nodes: CanvasNode[]; edges: CanvasEdge[] } {
  return {
    nodes: graph.nodes.map((node) => {
      const side = node.kind === "network" ? 44 : node.kind === "listener" ? 14 : 28;
      return {
        id: node.id,
        ref: node.ref,
        label: node.label,
        tone: toneOf(node, selection, emphasis),
        color: node.kind === "network" ? INFERNO.blood : INFERNO.ivory,
        shape: shapeOf(node),
        size: { width: side, height: side },
        fill: node.discovered || node.stale ? INFERNO.surface : node.kind === "network" ? NETWORK_FILL : INFERNO.ivory,
        broken: node.stale,
        double: node.kind === "network" && node.inScope,
      };
    }),
    edges: graph.links.map((link) => ({
      id: link.id,
      ref: link.ref,
      source: link.source,
      target: link.target,
      label: link.label,
      tone: toneOf(link, selection, emphasis),
      color: link.state ? STATE_COLOR[link.state] : INFERNO.blood,
      line: link.state ? STATE_LINE[link.state] : link.kind === "route" ? "dotted" : "solid",
      directed: link.kind !== "membership",
    })),
  };
}
