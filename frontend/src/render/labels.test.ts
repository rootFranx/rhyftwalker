import { afterEach, describe, expect, it } from "vitest";
import { chooseLabels, LabelLayer, labelSize, type Label, type LabelBox } from "./labels";

const box = (id: string, x: number, y: number, priority = 1): LabelBox => ({ id, x, y, width: 60, height: 16, priority });
const none = new Set<string>();

describe("choosing names", () => {
  it("shows no two that lie over each other, the more important first", () => {
    expect([...chooseLabels([box("a", 0, 0, 2), box("b", 30, 5, 1), box("c", 200, 0, 3)], none, 10)].sort()).toEqual(["b", "c"]);
  });

  it("keeps the one shown already, so names do not flicker", () => {
    const pair = [box("a", 0, 0), box("b", 30, 5)];
    expect([...chooseLabels(pair, none, 10)]).toEqual(["a"]);
    expect([...chooseLabels(pair, new Set(["b"]), 10)]).toEqual(["b"]);
  });

  it("covers no other object, but may touch its own", () => {
    const body = { x: 0, y: 0, width: 20, height: 20 };
    expect(chooseLabels([box("a", 0, 10)], none, 10, [{ id: "b", ...body }]).size).toBe(0);
    expect(chooseLabels([box("a", 0, 10)], none, 10, [{ id: "a", ...body }]).size).toBe(1);
  });

  it("stops at the limit", () => {
    expect(chooseLabels(Array.from({ length: 50 }, (_, i) => box(`l${i}`, i * 100, 0)), none, 12).size).toBe(12);
  });
});

describe("the layer of names", () => {
  afterEach(() => document.body.replaceChildren());
  const label = (id: string, name: string): Label => ({ ...box(id, 0, 0), ...labelSize(name, ""), name, detail: "", kind: "host", dim: false });

  it("sets hostile names as text and removes what is no longer shown", () => {
    const layer = new LabelLayer(document.body);
    layer.draw([label("a", "<img src=x onerror=alert(1)>")], []);
    expect(document.querySelector("img")).toBeNull();
    expect(document.body.textContent).toBe("<img src=x onerror=alert(1)>");
    layer.draw([], []);
    expect(document.body.textContent).toBe("");
    layer.dispose();
    expect(document.body.childElementCount).toBe(0);
  });
});
