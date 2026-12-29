import { Vector3 } from "three";
import { describe, expect, it } from "vitest";
import type { GraphLink } from "../graph/model";
import { curveOf, middleOfCurve } from "./curve";
import { OPENING } from "./scene";

const tunnel = (index: number, count: number): Pick<GraphLink, "kind" | "parallel"> => ({ kind: "tunnel", parallel: { index, count } });

describe("curveOf", () => {
  it.each([2, 3, 5])("separates %i parallel links, whichever way each one runs", (count) => {
    for (const end of [new Vector3(100, -20, 10), new Vector3(0, 0, 100), new Vector3(-80, 0, -60)]) {
      const start = new Vector3(0, 0, 0);
      for (let mask = 0; mask < 2 ** count; mask++) {
        const points = Array.from({ length: count }, (_, index) =>
          mask & (1 << index) ? middleOfCurve(end, start, tunnel(index, count)) : middleOfCurve(start, end, tunnel(index, count)),
        );
        points.forEach((p, i) => points.slice(i + 1).forEach((q) => expect(p.distanceTo(q)).toBeGreaterThan(20)));
      }
    }
  });

  it.each([2, 3, 4, 5])("keeps %i links apart on screen in the opening view", (count) => {
    const upwards = new Vector3(0, 1, 0).addScaledVector(OPENING, -OPENING.y).normalize();
    const heights = Array.from({ length: count }, (_, index) => middleOfCurve(new Vector3(0, 0, 0), new Vector3(100, 0, 0), tunnel(index, count)).dot(upwards)).sort((p, q) => p - q);
    heights.slice(1).forEach((y, i) => expect(y - heights[i]).toBeGreaterThan(8));
  });

  it("raises a lone tunnel straight up, and keeps an attachment on the ground", () => {
    expect(curveOf(tunnel(0, 1))).toMatchObject({ side: 0 });
    expect(curveOf(tunnel(0, 1)).up).toBeGreaterThan(0);
    expect(curveOf({ ...tunnel(0, 1), kind: "membership" })).toEqual({ up: 0, side: 0 });
  });
});
