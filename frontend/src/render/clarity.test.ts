import { describe, expect, it } from "vitest";
import { confusion } from "./clarity";

const at = (points: Record<string, [number, number]>) =>
  new Map(Object.entries(points).map(([id, [x, y]]) => [id, { x, y }]));

describe("confusion", () => {
  it("is zero when nothing overlaps", () => {
    const square = at({ a: [0, 0], b: [200, 0], c: [0, 200], d: [200, 200] });
    expect(confusion(square, [{ source: "a", target: "b" }, { source: "c", target: "d" }])).toBe(0);
  });

  it("counts crossings, but not links that share an end", () => {
    const square = at({ a: [0, 0], b: [200, 0], c: [0, 200], d: [200, 200] });
    expect(confusion(square, [{ source: "a", target: "d" }, { source: "b", target: "c" }])).toBe(1);
    expect(confusion(square, [{ source: "a", target: "d" }, { source: "a", target: "b" }])).toBe(0);
  });

  it("treats a node lying on an unrelated link as worse than a crossing", () => {
    expect(confusion(at({ a: [0, 0], b: [200, 0], c: [100, 5] }), [{ source: "a", target: "b" }])).toBeGreaterThan(1);
  });
});
