import { describe, expect, it } from "vitest";
import { host, iface, network, tunnel } from "../test/lab";
import { assembleInfrastructure } from "./assemble";
import { foldAtFirst, foldEmphasis, foldGraph, homesOf } from "./groups";
import { layoutGraph } from "./layout";

type Parts = Partial<Record<"hosts" | "networks" | "interfaces" | "tunnels", unknown[]>>;
const graphOf = (parts: Parts) => assembleInfrastructure({ hosts: [], networks: [], interfaces: [], tunnels: [], routes: [], ...parts } as Parameters<typeof assembleInfrastructure>[0]);
const apart = (a: { x: number; z: number }, b: { x: number; z: number }) => Math.hypot(a.x - b.x, a.z - b.z);

/** operator → pivot (on lan and servers), with `count` more hosts on servers. */
const site = (count = 3) => {
  const more = Array.from({ length: count }, (_, i) => host(`s${i}`, "target"));
  return graphOf({
    hosts: [host("op", "operator"), host("pivot"), host("desk", "target"), ...more],
    networks: [network("lan", "10.0.0.0/24"), network("servers", "10.0.1.0/24")],
    interfaces: [
      iface("a", "pivot", "lan", "10.0.0.1"), iface("b", "pivot", "servers", "10.0.1.1"), iface("c", "desk", "lan", "10.0.0.2"),
      ...more.map((item, i) => iface(`m${i}`, item.id, "servers", `10.0.1.${i + 2}`)),
    ],
    tunnels: [tunnel("t1", "op", "pivot"), tunnel("t2", "pivot", "s0")],
  });
};

describe("grouping by network", () => {
  it("draws a host on its network, and one that joins several between them", () => {
    const homes = homesOf(site());
    expect(homes.get("host:desk")).toBe("network:lan");
    expect(homes.get("host:s0")).toBe("network:servers");
    expect(homes.has("host:pivot")).toBe(false);
    expect(homes.has("host:op")).toBe(false);
  });

  it("folds a network into one object and keeps each tunnel to it", () => {
    const { graph, within } = foldGraph(site(), new Set(["network:servers"]));
    const ids = graph.nodes.map((node) => node.id);
    expect(ids).toEqual(expect.arrayContaining(["network:servers", "host:pivot", "host:desk"]));
    expect(ids).not.toContain("host:s0");
    expect(graph.nodes.find((node) => node.id === "network:servers")?.folded).toBe(3);
    expect(within.get("host:s1")).toBe("network:servers");
    expect(graph.links.find((link) => link.id === "tunnel:t2")).toMatchObject({ source: "host:pivot", target: "network:servers" });
  });

  it("never folds the operator's own machine away", () => {
    const graph = graphOf({
      hosts: [host("op", "operator"), host("a")], networks: [network("lan", "10.0.0.0/24")],
      interfaces: [iface("1", "op", "lan", "10.0.0.1"), iface("2", "a", "lan", "10.0.0.2")],
    });
    expect(foldGraph(graph, new Set(["network:lan"])).graph.nodes.map((node) => node.id).sort()).toEqual(["host:op", "network:lan"]);
  });

  it("shows a route into a folded network on the network", () => {
    const { within } = foldGraph(site(), new Set(["network:servers"]));
    const found = foldEmphasis({ highlighted: new Set(["host:pivot", "host:s0"]), critical: new Set(["host:s1"]) }, within)!;
    expect([...found.highlighted]).toEqual(["host:pivot", "network:servers"]);
    expect([...found.critical]).toEqual(["network:servers"]);
  });

  it("opens folded only when there is much to draw", () => {
    expect(foldAtFirst(site(30))).toEqual([]);
    expect(foldAtFirst(site(500))).toEqual(["network:servers"]);
  });
});

describe("layout", () => {
  it("gives the same places for the same records, in any order", () => {
    const graph = site(20);
    const again = { nodes: [...graph.nodes].reverse(), links: [...graph.links].reverse() };
    const [a, b] = [layoutGraph(graph), layoutGraph(again)];
    for (const [id, place] of a.places) expect(b.places.get(id), id).toEqual(place);
  });

  it("places what is further from the operator further along and lower", () => {
    const { places, tiers } = layoutGraph(site());
    const [op, pivot, servers] = ["host:op", "host:pivot", "network:servers"].map((id) => places.get(id)!);
    expect(op.x).toBeLessThan(pivot.x);
    expect(pivot.x).toBeLessThan(servers.x);
    expect(op.y).toBeGreaterThan(pivot.y);
    expect(pivot.y).toBeGreaterThan(servers.y);
    expect(tiers.map((tier) => tier.steps)).toEqual([0, 1, 2]);
  });

  it("puts nothing on top of anything else, and hosts inside their network", () => {
    const { places, radius, homes } = layoutGraph(site(60));
    const hosts = [...places].filter(([id]) => id.startsWith("host:"));
    for (const [id, place] of hosts) {
      for (const [other, there] of hosts) if (id < other) expect(apart(place, there), `${id} and ${other}`).toBeGreaterThan(18);
      const home = homes.get(id);
      if (home) expect(apart(place, places.get(home)!)).toBeLessThan(radius.get(home)!);
    }
    const [lan, servers] = [places.get("network:lan")!, places.get("network:servers")!];
    expect(apart(lan, servers)).toBeGreaterThan(radius.get("network:lan")! + radius.get("network:servers")!);
  });

  it("leaves a pinned object where it was put and moves nothing else", () => {
    const graph = site();
    const before = layoutGraph(graph).places;
    const after = layoutGraph(graph, { "host:op": { x: 500, z: -40 }, "host:desk": { x: 5, z: 6 } }).places;
    const lan = after.get("network:lan")!;
    expect(after.get("host:op")).toMatchObject({ x: 500, z: -40 });
    // Counted from its network, so it moves along with it.
    expect(after.get("host:desk")).toMatchObject({ x: lan.x + 5, z: lan.z + 6 });
    for (const [id, place] of before) if (!["host:op", "host:desk"].includes(id)) expect(after.get(id), id).toEqual(place);
  });

  it("places thousands of hosts at once", () => {
    const networks = Array.from({ length: 40 }, (_, i) => network(`n${i}`, `10.${i}.0.0/16`));
    const hosts = Array.from({ length: 4_000 }, (_, i) => host(`h${i}`, i ? "target" : "operator"));
    const graph = graphOf({
      hosts, networks,
      interfaces: hosts.map((item, i) => iface(`i${i}`, item.id, `n${i % 40}`, `10.${i % 40}.${i >> 8}.${i & 255}`)),
      tunnels: Array.from({ length: 39 }, (_, i) => tunnel(`t${i}`, `h${i}`, `h${i + 1}`)),
    });
    const start = performance.now();
    const { places } = layoutGraph(graph);
    // About 40 ms. The limit only catches work that grows with the square of the size.
    expect(performance.now() - start).toBeLessThan(1_500);
    expect(places.size).toBe(graph.nodes.length);
    expect([...places.values()].every((place) => Number.isFinite(place.x) && Number.isFinite(place.z))).toBe(true);
  });
});
