import { describe, expect, it } from "vitest";
import { host, iface, network, route, tunnel } from "../test/lab";
import { assembleInfrastructure } from "./assemble";
import { filterGraph, parseHidden, toggleHidden } from "./filter";

const graph = assembleInfrastructure({
  hosts: [host("kali", "operator"), host("jump", "pivot"), { ...host("odd", "unknown"), review_status: "discovered" }],
  networks: [network("n1", "10.0.0.0/24"), network("n2", "10.0.0.0/24")],
  interfaces: [iface("i1", "jump", "n1", "10.0.0.5"), iface("i2", "odd", "n2", "10.0.0.5")],
  tunnels: [tunnel("t1", "kali", "jump"), tunnel("t2", "kali", "jump", "disconnected"), tunnel("t3", "jump", null)],
  routes: [route("r1", "kali", "n1", "10.0.0.0/24")],
});
const shown = (hide: string) => {
  const { nodes, links } = filterGraph(graph, parseHidden(hide));
  return [...nodes, ...links].map((item) => item.id);
};

describe("filterGraph", () => {
  it("returns the same object when nothing is hidden, so nothing is redrawn", () => {
    expect(filterGraph(graph, parseHidden(null))).toBe(graph);
  });

  it("hides one network segment without touching another with the same range", () => {
    const left = shown("network:n1");
    expect(left).toContain("network:n2");
    expect(left).not.toContain("network:n1");
    expect(left).not.toContain("interface:i1");
    expect(left).not.toContain("route:r1");
  });

  it("hides tunnels by state, and a listener with its tunnel", () => {
    expect(shown("disconnected")).not.toContain("tunnel:t2");
    expect(shown("connected")).toContain("tunnel:t2");
    expect(shown("connected")).not.toContain("listener:t3");
  });

  it("keeps a parallel tunnel on its own arc when its neighbour is hidden", () => {
    const left = filterGraph(graph, parseHidden("disconnected")).links.find((link) => link.id === "tunnel:t1");
    expect(left?.parallel).toEqual(graph.links.find((link) => link.id === "tunnel:t1")?.parallel);
  });

  it("tells an unknown role from an unknown tunnel state, and leaves out unaccepted records", () => {
    expect(shown("unknown")).toContain("host:odd");
    expect(shown("unidentified")).not.toContain("host:odd");
    expect(shown("discovered")).not.toContain("host:odd");
  });

  it("toggles one token at a time", () => {
    expect(toggleHidden(parseHidden("network"), "stale")).toBe("network,stale");
    expect(toggleHidden(parseHidden("network"), "network")).toBe("");
  });
});
