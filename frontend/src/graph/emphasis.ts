import type { DependencyImpact, RouteAlternative, SinglePointsOfFailure } from "../api/types";
import type { EntityRef } from "./model";

/** Which drawn elements an analysis result singles out. Built only from backend answers. */
export interface Emphasis {
  highlighted: Set<string>;
  critical: Set<string>;
}

export type Tone = "selected" | "critical" | "highlighted" | "normal" | "dimmed";

export function routeEmphasis(route: RouteAlternative): Emphasis {
  return {
    highlighted: new Set([
      ...route.nodes.map((id) => `host:${id}`),
      ...route.hops.map((hop) => `tunnel:${hop.tunnel_id}`),
    ]),
    critical: new Set(),
  };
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
