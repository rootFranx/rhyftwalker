import { describe, expect, it } from "vitest";
import { explained, trace } from "../test/lab";
import { impactEmphasis, mergeEmphasis, routeEmphasis, routeLegs, spofEmphasis, toneOf } from "./emphasis";

const link = (id: string) => ({ id: `tunnel:${id}`, ref: { type: "tunnel" as const, id } });

describe("emphasis", () => {
  it("marks only the chosen tunnel of a parallel pair on a route", () => {
    const emphasis = routeEmphasis(explained("r", ["t1"]));
    expect(toneOf(link("t1"), null, emphasis)).toBe("highlighted");
    expect(toneOf(link("t2"), null, emphasis)).toBe("dimmed");
  });

  it("follows a route over the networks it crosses, in the direction it takes each link", () => {
    const route = explained("r", ["t1"]);
    expect([...routeEmphasis(route).highlighted].sort()).toEqual([
      "host:db", "host:operator", "host:pivot", "interface:i1", "interface:i2", "network:n1", "tunnel:t1",
    ]);
    expect(routeLegs(route.steps)).toEqual([
      { id: "tunnel:t1", reversed: false },
      { id: "interface:i1", reversed: false },
      { id: "interface:i2", reversed: true },
    ]);
  });

  it("goes through a gateway by its own address, and onto a range nobody else is recorded on", () => {
    const route = explained("r", ["t1"]);
    route.steps = [{ ...route.steps[1], kind: "gateway", route_id: "x", interface_ids: ["near", "far"] }];
    expect(routeLegs(route.steps)).toEqual([{ id: "interface:near", reversed: false }, { id: "interface:far", reversed: true }]);
    route.steps = [{ ...route.steps[0], kind: "gateway", route_id: "x", interface_ids: ["near"] }];
    route.steps[0].tunnel_id = null;
    expect(routeLegs(route.steps)).toEqual([{ id: "route:x", reversed: false }]);
    // Drawn from another host, so nothing walks along it.
    route.steps = [{ ...route.steps[0], kind: "beyond", interface_ids: [] }];
    expect(routeLegs(route.steps)).toEqual([]);
  });

  it("sets the step that is blocked apart from the rest", () => {
    const [broken] = trace().interpretations[0].unavailable;
    const emphasis = routeEmphasis(broken);
    expect([...emphasis.critical]).toEqual(["tunnel:t2"]);
    expect(emphasis.highlighted.has("interface:i1")).toBe(true);
  });

  it("shows a single point of failure as critical even on a highlighted route", () => {
    const spof = spofEmphasis({
      source_host_id: "a",
      already_unreachable_destination_host_ids: [],
      single_point_of_failure_hosts: [],
      single_point_of_failure_tunnels: [
        { tunnel_id: "t1", source_host_id: "a", target_host_id: "b", affected_destination_host_ids: ["b"] },
      ],
    });
    const merged = mergeEmphasis([{ highlighted: new Set(["tunnel:t1"]), critical: new Set() }, null, spof]);
    expect(toneOf(link("t1"), null, merged)).toBe("critical");
  });

  it("lets selection win, and leaves everything normal without an analysis", () => {
    const impact = impactEmphasis({ tunnel_id: "t1", impacted_tunnel_ids: ["t2"] });
    expect(toneOf(link("t2"), { type: "tunnel", id: "t2" }, impact)).toBe("selected");
    expect(toneOf(link("t2"), null, mergeEmphasis([null]))).toBe("normal");
  });
});
