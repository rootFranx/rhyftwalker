import { describe, expect, it } from "vitest";
import { dependency, host, iface, network, route, tunnel } from "../test/lab";
import { assembleDependencies, assembleInfrastructure } from "./assemble";

const build = (input: Partial<Parameters<typeof assembleInfrastructure>[0]>) =>
  assembleInfrastructure({ hosts: [], networks: [], interfaces: [], tunnels: [], routes: [], ...input });

describe("assembleInfrastructure", () => {
  it("keeps identical CIDRs behind different pivots as separate networks", () => {
    const graph = build({
      hosts: [host("a"), host("b")],
      networks: [network("n1", "10.0.0.0/24"), network("n2", "10.0.0.0/24")],
      interfaces: [iface("i1", "a", "n1", "10.0.0.5"), iface("i2", "b", "n2", "10.0.0.5")],
    });
    expect(graph.nodes.filter((n) => n.kind === "network").map((n) => n.id)).toEqual(["network:n1", "network:n2"]);
    expect(graph.links.map((l) => [l.source, l.target])).toEqual([
      ["host:a", "network:n1"],
      ["host:b", "network:n2"],
    ]);
  });

  it("keeps parallel tunnels as separate links, in both directions", () => {
    const { links } = build({
      hosts: [host("a"), host("b")],
      tunnels: [tunnel("t1", "a", "b"), tunnel("t2", "a", "b"), tunnel("t3", "b", "a")],
    });
    expect(links.map((l) => l.id)).toEqual(["tunnel:t1", "tunnel:t2", "tunnel:t3"]);
    expect(links.map((l) => l.parallel)).toEqual([
      { index: 0, count: 3, reversed: false },
      { index: 1, count: 3, reversed: false },
      { index: 2, count: 3, reversed: true },
    ]);
  });

  it("draws a tunnel without a target as a selectable listener", () => {
    const { nodes, links } = build({ hosts: [host("a")], tunnels: [tunnel("t1", "a", null)] });
    expect(nodes[1]).toMatchObject({ id: "listener:t1", kind: "listener", ref: { type: "tunnel", id: "t1" } });
    expect(links[0]).toMatchObject({ source: "host:a", target: "listener:t1" });
  });

  it("carries how far each record can be trusted", () => {
    const { nodes, links } = build({
      hosts: [{ ...host("a"), review_status: "discovered" }, host("b")],
      tunnels: [{ ...tunnel("t", "a", "b"), is_stale: true }],
    });
    expect(nodes.map((n) => n.discovered)).toEqual([true, false]);
    expect(links[0]).toMatchObject({ state: "connected", discovered: false, stale: true });
  });

  it("is unchanged by a re-check that only moves timestamps", () => {
    const at = (last_observed_at: string) =>
      build({ hosts: [{ ...host("a"), last_observed_at }], tunnels: [{ ...tunnel("t", "a", null), last_verified_at: last_observed_at }] });
    expect(at("2026-01-10T09:00:15Z")).toEqual(at("2026-01-10T09:00:00Z"));
  });

  it("draws a route only where the host is not already on the network", () => {
    const { links } = build({
      hosts: [host("a")],
      networks: [network("n", "10.0.0.0/24"), network("far", "10.9.0.0/24")],
      interfaces: [iface("i", "a", "n", "10.0.0.5")],
      routes: [route("r1", "a", "n", "10.0.0.0/24"), route("r2", "a", "far", "10.9.0.0/24"), route("r3", "a", null, "0.0.0.0/0")],
    });
    expect(links.map((l) => [l.id, l.kind])).toEqual([["interface:i", "membership"], ["route:r2", "route"]]);
  });

  it("skips links whose endpoints have not loaded", () => {
    const { links } = build({
      hosts: [host("a")],
      tunnels: [tunnel("t", "a", "missing")],
      interfaces: [iface("i", "a", "missing", "10.0.0.1"), iface("j", "a", null, "10.0.0.2")],
    });
    expect(links).toEqual([]);
  });
});

describe("assembleDependencies", () => {
  const tunnels = ["t1", "t2", "t3", "t4"].map((id) => tunnel(id, "a", "b"));
  const layersOf = (deps: ReturnType<typeof dependency>[]) =>
    Object.fromEntries(assembleDependencies(tunnels, deps, new Map()).nodes.map((n) => [n.ref.id, n.layer]));

  it("layers by the longest chain and points links the way failure spreads", () => {
    const deps = [dependency("x", "t2", "t1"), dependency("y", "t3", "t2"), dependency("z", "t3", "t1")];
    expect(layersOf(deps)).toEqual({ t1: 0, t2: 1, t3: 2 });
    const graph = assembleDependencies(tunnels, deps, new Map());
    expect(graph.links[0]).toMatchObject({ source: "tunnel:t1", target: "tunnel:t2" });
    expect(graph.unlinkedTunnelIds).toEqual(["t4"]);
  });

  it("terminates on a dependency cycle", () => {
    const layers = layersOf([dependency("x", "t1", "t2"), dependency("y", "t2", "t1")]);
    expect(Object.values(layers).every((layer) => layer >= 0)).toBe(true);
  });
});
