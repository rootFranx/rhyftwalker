import type { Tone } from "../graph/emphasis";
import type { GraphNode } from "../graph/model";

/** The name of something drawn, and the line beneath it. */
export function labelOf(node: GraphNode): { name: string; detail: string } {
  if (node.kind !== "network") return { name: node.label, detail: node.detail ?? "" };
  // Its range is on the second line, so it need not be in the name as well.
  const name = node.detail ? node.label.replace(` (${node.detail})`, "") : node.label;
  if (node.folded) return { name, detail: `${node.folded} ${node.folded === 1 ? "host" : "hosts"} folded` };
  return { name, detail: node.detail ?? "" };
}

const RANK: Record<string, number> = { operator: 0, pivot: 1, network: 2, target: 4, unknown: 5, listener: 6 };

/** Which names matter most when there is no room for all of them. Lower goes first. */
export const labelPriority = (node: GraphNode, tone: Tone): number =>
  (tone === "dimmed" ? 40 : tone === "normal" ? 10 : 0) + RANK[node.kind === "host" ? (node.role ?? "unknown") : node.kind];
