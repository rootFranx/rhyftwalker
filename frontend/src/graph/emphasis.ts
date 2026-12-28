import type { DependencyImpact, ExplainedRoute, RouteStep, SinglePointsOfFailure } from "../api/types";
import type { EntityRef } from "./model";

/** Which drawn elements an analysis result singles out. Built only from backend answers. */
export interface Emphasis {
  highlighted: Set<string>;
  critical: Set<string>;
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

/** Every link of a route in the order it takes them. */
export const routeLegs = (route: ExplainedRoute): Leg[] =>
  // What is known only from the other end of the route is drawn elsewhere.
  route.steps.filter((step) => step.kind !== "beyond").flatMap(legsOf);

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
  };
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
  if (emphasis.critical.has(element.id)) return "critical";
  return emphasis.highlighted.has(element.id) ? "highlighted" : "dimmed";
}
