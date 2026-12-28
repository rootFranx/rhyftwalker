import { describe, expect, it } from "vitest";
import { impactEmphasis, mergeEmphasis, routeEmphasis, spofEmphasis, toneOf } from "./emphasis";

const link = (id: string) => ({ id: `tunnel:${id}`, ref: { type: "tunnel" as const, id } });

describe("emphasis", () => {
  it("marks only the chosen tunnel of a parallel pair on a route", () => {
    const emphasis = routeEmphasis({
      nodes: ["a", "b"],
      hops: [{ source_host_id: "a", target_host_id: "b", tunnel_id: "t1", state: "connected", cost: 1 }],
      total_cost: 1,
    });
    expect(toneOf(link("t1"), null, emphasis)).toBe("highlighted");
    expect(toneOf(link("t2"), null, emphasis)).toBe("dimmed");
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
