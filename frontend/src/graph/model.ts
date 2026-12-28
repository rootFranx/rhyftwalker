import type { DependencyType, HostRole, TunnelState } from "../api/types";

/** The recorded object behind anything drawn. Selection always works on these. */
export type EntityType = "host" | "network" | "interface" | "tunnel";

export interface EntityRef {
  type: EntityType;
  id: string;
}

export const refKey = (ref: EntityRef): string => `${ref.type}:${ref.id}`;

export function parseRef(value: string | null): EntityRef | null {
  const match = /^(host|network|interface|tunnel):(.+)$/.exec(value ?? "");
  return match ? { type: match[1] as EntityType, id: match[2] } : null;
}

interface Provenance {
  /** null where the backend records no evidence source for this object type. */
  evidenceSource: string | null;
  createdAt: string;
  updatedAt: string;
}

export interface GraphNode extends Provenance {
  id: string;
  /** "listener" stands in for the missing far end of a tunnel with no target. */
  kind: "host" | "network" | "listener";
  ref: EntityRef;
  label: string;
  role?: HostRole;
  inScope?: boolean;
}

export interface GraphLink extends Provenance {
  id: string;
  kind: "tunnel" | "membership";
  ref: EntityRef;
  source: string;
  target: string;
  label: string;
  state?: TunnelState;
  stateUpdatedAt?: string | null;
  lastVerifiedAt?: string | null;
  /** Position among all links joining the same two nodes, in either direction. */
  parallel: { index: number; count: number; reversed: boolean };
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
