import { confusion } from "../render/clarity";
import { homesOf } from "./groups";
import type { GraphNode, InfrastructureGraph } from "./model";

export interface Place {
  x: number;
  y: number;
  z: number;
}

/**
 * Where the operator put something, on the ground plane. For a host drawn on a
 * network it is counted from the middle of that network, so it moves along.
 */
export type Pins = Record<string, { x: number; z: number }>;

/** Everything that is equally many steps away from where the operator starts. */
export interface Tier {
  steps: number;
  left: number;
  right: number;
  y: number;
  /** The furthest and the nearest edge. Its name goes at the nearest. */
  back: number;
  front: number;
}

export interface Layout {
  places: Map<string, Place>;
  /** How far each network extends around its middle. */
  radius: Map<string, number>;
  homes: Map<string, string>;
  tiers: Tier[];
}

const SEAT = 25;
const RIM = 15;
const LONE = 17;
const GAP = 26;
const TIER_GAP = 54;
const TIER_DROP = 20;

/** Rings of seats around the middle of a network. */
function ringsFor(count: number): number[] {
  const rings: number[] = [];
  for (let left = count; left > 0; ) {
    const radius = SEAT * (rings.length + 1) + (count <= 3 ? -3 : 0);
    const room = Math.min(left, Math.floor((2 * Math.PI * radius) / SEAT));
    rings.push(room);
    left -= room;
  }
  return rings;
}
const ringRadius = (ring: number, count: number) => SEAT * (ring + 1) + (count <= 3 ? -3 : 0);
const plateRadius = (count: number) => (count === 0 ? 19 : ringRadius(ringsFor(count).length - 1, count) + RIM);

/** What is placed as one: a network with the hosts on it, or a host on its own. */
interface Unit {
  id: string;
  name: string;
  radius: number;
  rank: number;
  near: Map<Unit, number>;
  tier: number;
  x: number;
  z: number;
}

const RANK: Record<string, number> = { operator: 0, pivot: 1, target: 3, unknown: 4 };
const rankOf = (node: GraphNode) => (node.kind === "network" ? 2 : (RANK[node.role ?? "unknown"] ?? 4));

/** Steps from the nearest of `roots`. What cannot be got to from there is left out. */
function spread(roots: Unit[]): Unit[] {
  const found = new Set(roots);
  for (const unit of roots) unit.tier = 0;
  for (const unit of found) {
    for (const next of unit.near.keys()) {
      if (found.has(next)) continue;
      next.tier = unit.tier + 1;
      found.add(next);
    }
  }
  return [...found];
}

const mean = (values: number[]) => values.reduce((sum, value) => sum + value, 0) / values.length;

/** Puts one connected part into columns by steps, each ordered so that its links cross little. */
function arrange(units: Unit[], sweeps: number) {
  const byTier: Unit[][] = [];
  for (const unit of units) (byTier[unit.tier] ??= []).push(unit);
  const pull = (unit: Unit, on: (tier: number) => boolean) => {
    const near = [...unit.near].filter(([other]) => on(other.tier));
    const weight = near.reduce((sum, [, count]) => sum + count, 0);
    return weight ? near.reduce((sum, [other, count]) => sum + other.z * count, 0) / weight : null;
  };

  const place = (sweep: number) => {
    let left = 0;
    byTier.forEach((column, tier) => {
      const wished = new Map(column.map((unit) => [unit, pull(unit, (other) => (sweep % 2 ? other !== tier : other < tier)) ?? (sweep ? unit.z : 0)]));
      column.sort((a, b) => wished.get(a)! - wished.get(b)! || a.rank - b.rank || b.radius - a.radius || a.name.localeCompare(b.name) || a.id.localeCompare(b.id));
      // A long column is folded into several, about as wide as they are deep.
      const area = column.reduce((sum, unit) => sum + (2 * unit.radius + GAP) ** 2, 0);
      const limit = Math.max(300, 1.15 * Math.sqrt(area), 2 * Math.max(...column.map((unit) => unit.radius)));
      const files: Unit[][] = [[]];
      let used = 0;
      for (const unit of column) {
        const size = 2 * unit.radius + GAP;
        if (used + size > limit + GAP && files.at(-1)!.length) {
          files.push([]);
          used = 0;
        }
        files.at(-1)!.push(unit);
        used += size;
      }
      for (const file of files) {
        const width = Math.max(...file.map((unit) => unit.radius));
        let edge = -Infinity;
        for (const unit of file) {
          const wish = files.length > 1 ? 0 : wished.get(unit)!;
          unit.z = Math.max(wish, edge + unit.radius);
          edge = unit.z + unit.radius + GAP;
          unit.x = left + width;
        }
        // Pushing apart moved everything one way; move it back by as much as it moved on average.
        const shift = files.length > 1 ? (file[0].z - file[0].radius + edge - GAP) / 2 : mean(file.map((unit) => unit.z - wished.get(unit)!));
        for (const unit of file) unit.z -= shift;
        left += 2 * width + GAP;
      }
      left += TIER_GAP - GAP;
    });
  };

  const positions = () => new Map(units.map((unit) => [unit.id, { x: unit.x, y: unit.z }]));
  const links = units.flatMap((unit) => [...unit.near.keys()].filter((other) => unit.id < other.id).map((other) => ({ source: unit.id, target: other.id })));
  let best: { score: number; at: Map<Unit, [number, number]> } | undefined;
  for (let sweep = 0; sweep < sweeps; sweep++) {
    place(sweep);
    if (sweeps === 1) return;
    const score = confusion(positions(), links, 24);
    if (!best || score < best.score) best = { score, at: new Map(units.map((unit) => [unit, [unit.x, unit.z]])) };
    if (score === 0) break;
  }
  for (const [unit, [x, z]] of best!.at) [unit.x, unit.z] = [x, z];
}

/**
 * Places everything by what it means: how many steps it is from the operator,
 * and which network it is on. The same records always give the same picture, and
 * it takes no simulation, so thousands of objects are placed at once.
 */
export function layoutGraph(graph: InfrastructureGraph, pins: Pins = {}): Layout {
  const nodeById = new Map(graph.nodes.map((node) => [node.id, node]));
  const homes = homesOf(graph);
  const members = new Map<string, GraphNode[]>();
  for (const [host, network] of homes) {
    const node = nodeById.get(host);
    if (node && nodeById.has(network)) members.set(network, [...(members.get(network) ?? []), node]);
  }

  const units = new Map<string, Unit>();
  const unitOf = (id: string): Unit | undefined => units.get(homes.get(id) ?? id);
  for (const node of graph.nodes) {
    if (node.kind === "listener" || homes.has(node.id)) continue;
    const on = members.get(node.id) ?? [];
    units.set(node.id, {
      id: node.id,
      name: node.label,
      radius: node.kind === "network" ? plateRadius(on.length) : LONE,
      rank: Math.min(rankOf(node), ...on.map(rankOf)),
      near: new Map(),
      tier: 0,
      x: 0,
      z: 0,
    });
  }
  for (const link of graph.links) {
    const [a, b] = [unitOf(link.source), unitOf(link.target)];
    if (!a || !b || a === b) continue;
    a.near.set(b, (a.near.get(b) ?? 0) + 1);
    b.near.set(a, (b.near.get(a) ?? 0) + 1);
  }

  // The part the operator is in comes first. Whatever is joined to nothing goes last, together.
  const waiting = new Set([...units.values()].sort((a, b) => a.rank - b.rank || b.near.size - a.near.size || a.name.localeCompare(b.name) || a.id.localeCompare(b.id)));
  let main: Unit[] = [];
  const lone: Unit[] = [];
  let front = -Infinity;
  const settle = (part: Unit[]) => {
    const top = Math.min(...part.map((unit) => unit.z - unit.radius));
    const shift = front === -Infinity ? 0 : front + 90 - top;
    for (const unit of part) unit.z += shift;
    front = Math.max(front, ...part.map((unit) => unit.z + unit.radius));
  };
  while (waiting.size) {
    const first = waiting.values().next().value!;
    const start = main.length === 0 && first.rank === 0;
    const part = spread(start ? [...waiting].filter((unit) => unit.rank === 0) : [first]);
    for (const unit of part) waiting.delete(unit);
    if (part.length === 1 && !start) {
      lone.push(first);
      continue;
    }
    if (start) main = part;
    arrange(part, part.length > 90 ? 1 : 8);
    settle(part);
  }
  if (lone.length) {
    for (const unit of lone) unit.tier = 0;
    arrange(lone, 1);
    settle(lone);
  }

  for (const unit of units.values()) {
    const pin = pins[unit.id];
    if (pin) [unit.x, unit.z] = [pin.x, pin.z];
  }

  const steps = new Map<number, Unit[]>();
  for (const unit of main) if (!pins[unit.id]) steps.set(unit.tier, [...(steps.get(unit.tier) ?? []), unit]);
  const edge = (on: Unit[], axis: "x" | "z", side: 1 | -1) => side * Math.max(...on.map((unit) => side * unit[axis] + unit.radius)) + side * 14;
  const tiers = [...steps].map(
    ([tier, on]): Tier => ({
      steps: tier, y: -tier * TIER_DROP,
      left: edge(on, "x", -1), right: edge(on, "x", 1), back: edge(on, "z", -1), front: edge(on, "z", 1),
    }),
  );

  const places = new Map<string, Place>();
  const radius = new Map<string, number>();
  const neighbours = new Map<string, Unit[]>();
  for (const link of graph.links) {
    if (link.kind === "membership") continue;
    for (const [here, there] of [[link.source, link.target], [link.target, link.source]]) {
      const unit = unitOf(there);
      if (unit && unit !== unitOf(here)) neighbours.set(here, [...(neighbours.get(here) ?? []), unit]);
    }
  }
  for (const unit of units.values()) {
    const node = nodeById.get(unit.id)!;
    const y = -unit.tier * TIER_DROP;
    places.set(unit.id, { x: unit.x, y, z: unit.z });
    if (node.kind !== "network") continue;
    radius.set(unit.id, unit.radius);
    const on = members.get(unit.id) ?? [];
    const rings = ringsFor(on.length);
    const seats = rings.flatMap((room, ring) =>
      Array.from({ length: room }, (_, index) => ({ ring, angle: (2 * Math.PI * (index + (ring % 2) / 2)) / room + Math.PI / 6 })),
    );
    // Hosts that lead elsewhere sit at the edge that faces it. The rest fill up in order.
    const facing = (host: GraphNode) => {
      const others = neighbours.get(host.id);
      return others ? Math.atan2(mean(others.map((other) => other.z)) - unit.z, mean(others.map((other) => other.x)) - unit.x) : null;
    };
    const queue = on
      .map((host) => ({ host, angle: facing(host) }))
      .sort((a, b) => Number(a.angle === null) - Number(b.angle === null) || rankOf(a.host) - rankOf(b.host) || a.host.label.localeCompare(b.host.label, undefined, { numeric: true }) || a.host.id.localeCompare(b.host.id));
    for (const { host, angle } of queue) {
      let pick = 0;
      if (angle !== null) {
        const cost = seats.map((seat) => (rings.length - 1 - seat.ring) * 2 + Math.abs(Math.atan2(Math.sin(seat.angle - angle), Math.cos(seat.angle - angle))));
        pick = cost.indexOf(Math.min(...cost));
      }
      const [seat] = seats.splice(pick, 1);
      const pin = pins[host.id];
      const distance = ringRadius(seat.ring, on.length);
      const offset = pin ?? { x: distance * Math.cos(seat.angle), z: distance * Math.sin(seat.angle) };
      places.set(host.id, { x: unit.x + offset.x, y, z: unit.z + offset.z });
    }
  }

  const beside = new Map<string, number>();
  for (const link of graph.links) {
    if (nodeById.get(link.target)?.kind !== "listener") continue;
    const host = places.get(link.source);
    if (!host) continue;
    const index = beside.get(link.source) ?? 0;
    beside.set(link.source, index + 1);
    // Behind and to the right, clear of the name in front of it.
    const angle = -0.55 - index * 0.8;
    places.set(link.target, { x: host.x + 24 * Math.cos(angle), y: host.y, z: host.z + 24 * Math.sin(angle) });
  }
  return { places, radius, homes, tiers };
}
