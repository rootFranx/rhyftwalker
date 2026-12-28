import { expect, it } from "vitest";
import { host, tunnel } from "../test/lab";
import { assembleInfrastructure } from "./assemble";
import { changesBetween } from "./changes";

const read = (input: Partial<Parameters<typeof assembleInfrastructure>[0]>) =>
  assembleInfrastructure({ hosts: [host("a"), host("b")], networks: [], interfaces: [], tunnels: [], routes: [], ...input });

it("reports additions, state changes and records going stale, and nothing else", () => {
  const before = read({ tunnels: [tunnel("t1", "a", "b"), tunnel("t2", "a", "b")] });
  const after = read({
    hosts: [{ ...host("a"), is_stale: true }, host("b"), host("c")],
    tunnels: [tunnel("t1", "a", "b", "disconnected"), { ...tunnel("t2", "a", "b"), last_verified_at: "2026-02-01T00:00:00Z" }],
  });
  expect(changesBetween(before, after).map(({ id, kind, state }) => [id, kind, state])).toEqual([
    ["host:a", "stale", undefined],
    ["host:c", "added", undefined],
    ["tunnel:t1", "state", "disconnected"],
  ]);
  expect(changesBetween(before, before)).toEqual([]);
});
