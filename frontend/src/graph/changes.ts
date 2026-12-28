import type { TunnelState } from "../api/types";
import type { EntityRef, InfrastructureGraph } from "./model";

export interface Change {
  /** Id of the drawn element. */
  id: string;
  ref: EntityRef;
  label: string;
  kind: "added" | "state" | "returned" | "stale";
  state?: TunnelState;
}

/** What differs between two readings of the record: the only thing that may animate as news. */
export function changesBetween(before: InfrastructureGraph, after: InfrastructureGraph): Change[] {
  const changes: Change[] = [];
  const old = new Map([...before.nodes, ...before.links].map((item) => [item.id, item]));
  for (const item of [...after.nodes, ...after.links]) {
    const was = old.get(item.id);
    const base = { id: item.id, ref: item.ref, label: item.label };
    // A tunnel's listener end is part of the tunnel, not news of its own.
    if (item.kind === "listener") continue;
    if (!was) changes.push({ ...base, kind: "added", state: "state" in item ? item.state : undefined });
    else if ("state" in item && "state" in was && item.state !== was.state) {
      changes.push({ ...base, kind: "state", state: item.state });
    } else if (item.stale !== was.stale) changes.push({ ...base, kind: item.stale ? "stale" : "returned" });
  }
  return changes;
}
