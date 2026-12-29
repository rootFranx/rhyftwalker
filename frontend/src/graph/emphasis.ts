import type { DependencyImpact, ExplainedRoute, RouteStep, SinglePointsOfFailure } from "../api/types";
import { refKey, type EntityRef, type InfrastructureGraph } from "./model";

/** Which drawn elements an analysis result singles out. Built only from backend answers. */
export interface Emphasis {
  highlighted: Set<string>;
  critical: Set<string>;
  /** Drawn as usual while everything else steps back. */
  kept?: Set<string>;
  /** The part being looked at right now, such as one step of a route. */
  current?: Set<string>;
}

export type Tone = "selected" | "critical" | "highlighted" | "normal" | "dimmed";

/** A drawn link a route follows. Interfaces are drawn from host to network. */
export interface Leg {
  id: string;
  reversed: boolean;
}

function legsOf(step: RouteStep): Leg[] {
  if (step.tunnel_id) return [{ id: `tunnel:${step.tunnel_id}`, reversed: false }];
  const [near, far] = step.interface_ids.map((id) => `interface:${id}`);
  const enters = step.kind === "attached" || step.kind === "gateway";
  if (step.kind === "gateway" && far) {
    return [{ id: near, reversed: false }, { id: far, reversed: true }];
  }
  // A route that leads to a network over nothing recorded is drawn as itself.
  if (step.route_id && (step.kind !== "attached" || !near)) return [{ id: `route:${step.route_id}`, reversed: false }];
  return near ? [{ id: near, reversed: !enters }] : [];
}

/** Every link of these steps in the order it takes them. */
export const routeLegs = (steps: RouteStep[]): Leg[] =>
  // What is known only from the other end of the route is drawn elsewhere.
  steps.filter((step) => step.kind !== "beyond").flatMap(legsOf);

/** Everything drawn that one step of a route goes over. */
export const stepElements = (step: RouteStep): string[] => [
  ...[step.origin, step.to].flatMap((place) => (place.id ? [`${place.type}:${place.id}`] : [])),
  ...(step.network_id ? [`network:${step.network_id}`] : []),
  ...legsOf(step).map((leg) => leg.id),
];

/** The places and links a route uses. Where it is broken stands out from the rest. */
export function routeEmphasis(route: ExplainedRoute): Emphasis {
  const highlighted = new Set<string>();
  const critical = new Set<string>();
  for (const step of route.steps) {
    for (const place of [step.origin, step.to]) if (place.id) highlighted.add(`${place.type}:${place.id}`);
    if (step.network_id) highlighted.add(`network:${step.network_id}`);
    for (const leg of legsOf(step)) (step.blocked ? critical : highlighted).add(leg.id);
  }
  return { highlighted, critical };
}

export function spofEmphasis(result: SinglePointsOfFailure): Emphasis {
  const affected = [
    ...result.single_point_of_failure_hosts,
    ...result.single_point_of_failure_tunnels,
  ].flatMap((item) => item.affected_destination_host_ids);
  return {
    highlighted: new Set([result.source_host_id, ...affected].map((id) => `host:${id}`)),
    critical: new Set([
      ...result.single_point_of_failure_hosts.map((item) => `host:${item.host_id}`),
      ...result.single_point_of_failure_tunnels.map((item) => `tunnel:${item.tunnel_id}`),
    ]),
  };
}

export function impactEmphasis(result: DependencyImpact): Emphasis {
  return {
    highlighted: new Set([`tunnel:${result.tunnel_id}`]),
    critical: new Set(result.impacted_tunnel_ids.map((id) => `tunnel:${id}`)),
  };
}

export function mergeEmphasis(parts: (Emphasis | null)[]): Emphasis | null {
  const present = parts.filter((part) => part !== null);
  if (present.length === 0) return null;
  return {
    highlighted: new Set(present.flatMap((part) => [...part.highlighted])),
    critical: new Set(present.flatMap((part) => [...part.critical])),
    kept: new Set(present.flatMap((part) => [...(part.kept ?? [])])),
    current: new Set(present.flatMap((part) => [...(part.current ?? [])])),
  };
}

/** An object with everything it is directly joined to, and what runs beside it. */
export function neighbourhood(graph: InfrastructureGraph, selection: EntityRef): Emphasis {
  const own = [...graph.nodes, ...graph.links].filter((item) => refKey(item.ref) === refKey(selection)).map((item) => item.id);
  const kept = new Set(own);
  for (const link of graph.links) {
    if (![link.id, link.source, link.target].some((id) => own.includes(id))) continue;
    for (const id of [link.id, link.source, link.target]) kept.add(id);
  }
  if (!graph.nodes.some((node) => own.includes(node.id))) {
    // The other links between the same two ends are what one would use instead.
    for (const link of graph.links) if (kept.has(link.source) && kept.has(link.target)) kept.add(link.id);
  }
  return { highlighted: new Set(), critical: new Set(), kept };
}

export function toneOf(
  element: { id: string; ref: EntityRef },
  selection: EntityRef | null,
  emphasis: Emphasis | null,
): Tone {
  if (selection && element.ref.type === selection.type && element.ref.id === selection.id) {
    return "selected";
  }
  if (!emphasis) return "normal";
  if (emphasis.current?.has(element.id)) return "selected";
  if (emphasis.critical.has(element.id)) return "critical";
  if (emphasis.highlighted.has(element.id)) return "highlighted";
  return emphasis.kept?.has(element.id) ? "normal" : "dimmed";
}
