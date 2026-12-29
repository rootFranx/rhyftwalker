import type { DependencyType, HostRole, TunnelState } from "../api/types";

/** The recorded object behind anything drawn. Selection always works on these. */
export type EntityType = "host" | "network" | "interface" | "tunnel" | "route";

export interface EntityRef {
  type: EntityType;
  id: string;
}

export const refKey = (ref: EntityRef): string => `${ref.type}:${ref.id}`;

export function parseRef(value: string | null): EntityRef | null {
  const match = /^(host|network|interface|tunnel|route):(.+)$/.exec(value ?? "");
  return match ? { type: match[1] as EntityType, id: match[2] } : null;
}

/** Only what is drawn. Timestamps stay out, so a routine re-check redraws nothing. */
interface Trust {
  /** Reported by a source and not yet accepted by an operator. */
  discovered: boolean;
  /** No source sees it any longer, or none has looked for a day. */
  stale: boolean;
}

export interface GraphNode extends Trust {
  id: string;
  /** "listener" stands in for the missing far end of a tunnel with no target. */
  kind: "host" | "network" | "listener";
  ref: EntityRef;
  label: string;
  /** Drawn beneath the name: a range or an address. */
  detail?: string;
  role?: HostRole;
  inScope?: boolean;
  /** Hosts of a folded network that are not drawn on their own. */
  folded?: number;
}

export interface GraphLink extends Trust {
  id: string;
  /** "route" is a routing-table line: the host can send there, but is not on it. */
  kind: "tunnel" | "membership" | "route";
  ref: EntityRef;
  source: string;
  target: string;
  label: string;
  state?: TunnelState;
  /** Position among all links joining the same two nodes, in either direction. */
  parallel: { index: number; count: number };
}

export interface InfrastructureGraph {
  nodes: GraphNode[];
  links: GraphLink[];
}

export interface DependencyNode {
  id: string;
  ref: EntityRef;
  label: string;
  state: TunnelState;
  /** 0 = depends on nothing recorded; higher = further downstream. */
  layer: number;
  order: number;
}

export interface DependencyLink {
  id: string;
  /** Runs prerequisite -> dependent, the direction a failure spreads. */
  source: string;
  target: string;
  type: DependencyType;
}

export interface DependencyGraph {
  nodes: DependencyNode[];
  links: DependencyLink[];
  /** Tunnels with no recorded dependency in either direction. */
  unlinkedTunnelIds: string[];
}
