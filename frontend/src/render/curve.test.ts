import { Vector3 } from "three";
import { describe, expect, it } from "vitest";
import { curveOf } from "./curve";

/** The control-point formula three-forcegraph applies to curved links. */
function controlPoint(start: Vector3, end: Vector3, curvature: number, rotation: number) {
  const line = new Vector3().subVectors(end, start);
  return line
    .clone()
    .multiplyScalar(curvature)
    .cross(new Vector3(0, 0, 1))
    .applyAxisAngle(line.clone().normalize(), rotation)
    .add(new Vector3().addVectors(start, end).divideScalar(2));
}

describe("curveOf", () => {
  it.each([2, 3, 5])("separates %i parallel links, whichever way each one runs", (count) => {
    const [a, b] = [new Vector3(0, 0, 0), new Vector3(100, 20, 10)];
    for (let mask = 0; mask < 2 ** count; mask++) {
      const points = Array.from({ length: count }, (_, index) => {
        const reversed = Boolean(mask & (1 << index));
        const { curvature, rotation } = curveOf({ parallel: { index, count, reversed } });
        return reversed ? controlPoint(b, a, curvature, rotation) : controlPoint(a, b, curvature, rotation);
      });
      points.forEach((p, i) => points.slice(i + 1).forEach((q) => expect(p.distanceTo(q)).toBeGreaterThan(20)));
    }
  });

  it.each([2, 3, 4, 5])("keeps %i links apart on screen in the opening view", (count) => {
    const [a, b] = [new Vector3(0, 0, 0), new Vector3(100, 0, 0)];
    const heights = Array.from({ length: count }, (_, index) => {
      const { curvature, rotation } = curveOf({ parallel: { index, count, reversed: false } });
      return controlPoint(a, b, curvature, rotation).y; // the camera looks along z
    }).sort((p, q) => p - q);
    heights.slice(1).forEach((y, i) => expect(y - heights[i]).toBeGreaterThan(8));
  });

  it("draws a lone link straight", () => {
    expect(curveOf({ parallel: { index: 0, count: 1, reversed: true } }).curvature).toBe(0);
  });
});
