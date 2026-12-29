import type { APIRequestContext, Page } from "@playwright/test";
import { API, clickOnCanvas, expect, test, visitCanvas, type Lab } from "./lab";

const shot = (name: string) => ({ path: `test-results/shots/${name}.png` });
const at = (page: Page, id: string) => page.evaluate((key) => window.__RHYFT_E2E__!.screenPosition!(key), id);
const saved = async (request: APIRequestContext, lab: Lab) => (await request.get(`${API}/operations/${lab.op}/layout`)).json();
const settle = (page: Page) => page.waitForTimeout(900);
const near = (a: { x: number; y: number }, b: { x: number; y: number }, by = 3) => Math.hypot(a.x - b.x, a.y - b.y) < by;

/** Turning glides to a stop, a frame at a time. */
async function still(page: Page, id: string) {
  let last = await at(page, id);
  await expect(async () => {
    const before = last;
    await page.waitForTimeout(400);
    last = await at(page, id);
    expect(near(last!, before!, 0.5)).toBe(true);
  }).toPass();
  return last!;
}

async function drag(page: Page, id: string, dx: number, dy: number) {
  const from = (await at(page, id))!;
  await page.mouse.move(from.x, from.y, { steps: 3 });
  await page.waitForTimeout(200);
  await page.mouse.down();
  await page.mouse.move(from.x + dx, from.y + dy, { steps: 8 });
  await page.mouse.up();
  await settle(page);
  return from;
}

for (const view of ["3d", "2d"] as const) {
  const path = view === "2d" ? "topology?view=2d" : "topology";

  test(`${view}: what is dragged stays there, also after a reload, until it is let go`, async ({ page, lab, request }) => {
    await visitCanvas(page, lab, path);
    await settle(page);
    const id = `host:${lab.hosts.operator}`;
    const other = `host:${lab.hosts.dc}`;
    const [others, before] = [await at(page, other), await drag(page, id, 50, 60)];
    const after = (await at(page, id))!;
    expect(near(after, { x: before.x + 50, y: before.y + 60 }, 12), JSON.stringify([before, after])).toBe(true);
    expect(near((await at(page, other))!, others!), "nothing else moved").toBe(true);
    await expect.poll(async () => Object.keys((await saved(request, lab)).pins)).toEqual([id]);

    const { pins } = await saved(request, lab);
    await page.reload();
    await page.waitForFunction(() => window.__RHYFT_E2E__?.settled);
    await page.getByText("Arrange", { exact: true }).click();
    await expect(page.getByText("1 object stays where you put it.")).toBeVisible();
    expect((await saved(request, lab)).pins).toEqual(pins);
    await page.getByRole("button", { name: "Arrange everything again" }).click();
    await expect.poll(async () => (await saved(request, lab)).pins).toEqual({});
  });

  test(`${view}: a network folds into one object that is still there after a reload`, async ({ page, lab, request }) => {
    await visitCanvas(page, lab, path);
    const [db, home] = [`host:${lab.hosts.db}`, `network:${lab.networks.branchA}`];
    await page.getByText("Arrange", { exact: true }).click();
    await page.getByRole("button", { name: "Fold all", exact: true }).click();
    await expect.poll(async () => (await saved(request, lab)).folded?.length).toBeGreaterThan(0);
    await settle(page);
    await page.screenshot(shot(`folded-${view}`));
    await page.reload();
    await page.waitForFunction(() => window.__RHYFT_E2E__?.settled);
    await page.getByText("Arrange", { exact: true }).click();
    await expect(page.getByRole("button", { name: "Fold all", exact: true })).toBeDisabled();
    await page.getByRole("button", { name: "Unfold all" }).click();
    await expect.poll(() => at(page, db)).not.toBeNull();
    expect(await at(page, home)).not.toBeNull();
  });
}

test("3d: the view opens from where it was last looked at", async ({ page, lab, request }) => {
  await visitCanvas(page, lab, "topology");
  await settle(page);
  // Until it is turned it opens fitted to whatever is recorded by then.
  expect((await saved(request, lab)).camera).toBeNull();
  const id = `host:${lab.hosts.dc}`;
  const first = (await at(page, id))!;
  await page.mouse.move(700, 800);
  await page.mouse.down();
  await page.mouse.move(850, 740, { steps: 8 });
  await page.mouse.up();
  const turned = await still(page, id);
  expect(near(first, turned, 10)).toBe(false);
  await page.waitForTimeout(1_000);
  expect((await saved(request, lab)).camera).not.toBeNull();

  await page.reload();
  await page.waitForFunction(() => window.__RHYFT_E2E__?.settled);
  const again = await still(page, id);
  expect(near(again, turned, 4), JSON.stringify([turned, again])).toBe(true);
});

/** Chooses it as a person would, and returns once the view has arrived and is saved. */
async function lookFrom(page: Page, request: APIRequestContext, lab: Lab, where: "The front" | "Above") {
  const hosts = Object.values(lab.hosts).map((id) => `host:${id}`);
  const before = await Promise.all(hosts.map((id) => at(page, id)));
  const button = page.getByRole("button", { name: where, exact: true });
  if (!(await button.isVisible())) await page.getByText("Arrange", { exact: true }).click();
  await button.click();
  // The direction it is seen from. Nothing is saved for the front, because that is where it opens.
  await expect
    .poll(async () => {
      const { camera } = await saved(request, lab);
      if (!camera) return "The front";
      const [x, y, z] = camera.position.map((part: number, n: number) => part - camera.target[n]);
      return y / Math.hypot(x, y, z) > 0.999 ? "Above" : "elsewhere";
    }, { message: `seen from: ${where}` })
    .toBe(where);
  await still(page, hosts[0]);
  const after = await Promise.all(hosts.map((id) => at(page, id)));
  expect(after.some((point, n) => point && !(before[n] && near(point, before[n], 10))), "what is drawn moved").toBe(true);
  return after;
}

test("3d: the front and above work on a view that was only just opened", async ({ page, lab, request }) => {
  await visitCanvas(page, lab, "topology");
  await still(page, `host:${lab.hosts.dc}`);
  const opening = await Promise.all(Object.values(lab.hosts).map((id) => at(page, `host:${id}`)));
  await lookFrom(page, request, lab, "Above");
  const front = await lookFrom(page, request, lab, "The front");
  front.forEach((point, n) => expect(near(point!, opening[n]!), "the front is where it opens").toBe(true));
});

const ASIDE = { position: [420, 160, 60], target: [60, 0, 0] };
const FIRST: Record<string, (page: Page) => Promise<unknown>> = {
  "a saved view is restored": async () => undefined,
  "the window changes size": (page) => page.setViewportSize({ width: 1180, height: 760 }),
  "2D and back": async (page) => {
    await page.getByRole("button", { name: "2D", exact: true }).click();
    await expect(page.getByTestId("graph-2d")).toBeVisible();
    await page.getByRole("button", { name: "3D", exact: true }).click();
    await expect(page.getByTestId("topology-3d")).toBeVisible();
  },
  "folding and unfolding": async (page) => {
    await page.getByText("Arrange", { exact: true }).click();
    await page.getByRole("button", { name: "Fold all", exact: true }).click();
    await page.getByRole("button", { name: "Unfold all" }).click();
  },
};
for (const [name, first] of Object.entries(FIRST)) {
  test(`3d: the front and above work after ${name}`, async ({ page, lab, request }) => {
    await request.patch(`${API}/operations/${lab.op}/layout`, { data: { camera: ASIDE } });
    await visitCanvas(page, lab, "topology");
    await first(page);
    await settle(page);
    await lookFrom(page, request, lab, "The front");
    await lookFrom(page, request, lab, "Above");
    await lookFrom(page, request, lab, "The front");
  });
}

test("3d: a canvas that changes size does not count as looking elsewhere", async ({ page, lab, request }) => {
  await visitCanvas(page, lab, "topology");
  await settle(page);
  const { width, height } = page.viewportSize()!;
  await page.setViewportSize({ width: width - 200, height: height - 60 });
  await page.waitForTimeout(1_500);
  expect((await saved(request, lab)).camera).toBeNull();
});

test("3d: a route is walked step by step and the place of the step is singled out", async ({ page, lab }) => {
  await visitCanvas(page, lab, `topology?from=${lab.hosts.operator}&to=${lab.hosts.dc}`);
  const panel = page.getByRole("complementary", { name: "Route" });
  await panel.getByRole("button", { name: "Walk it" }).click();
  await expect(page).toHaveURL(/step=0/);
  await panel.getByRole("button", { name: "Next" }).click();
  await expect(page).toHaveURL(/step=1/);
  await settle(page);
  await page.screenshot(shot("route-step"));
  await page.reload();
  await expect(panel.getByRole("button", { name: "Next" })).toBeVisible();
  await expect(page).toHaveURL(/step=1/);
});

test("nothing on the canvas moves while nothing changes", async ({ page, lab }) => {
  // The ring around an alert moves until someone has seen it. Nothing else may: it would read as traffic.
  await visitCanvas(page, lab, "topology");
  await page.getByRole("button", { name: "Acknowledge", exact: true }).click();
  await expect(page.getByText("alert not acknowledged")).toHaveCount(0);
  await page.waitForTimeout(2_000);
  const clip = { x: 300, y: 200, width: 700, height: 450 };
  const one = await page.screenshot({ clip });
  await page.waitForTimeout(1_200);
  expect((await page.screenshot({ clip })).equals(one)).toBe(true);
});

test("clicking a folded network offers to unfold it", async ({ page, lab, request }) => {
  await request.patch(`${API}/operations/${lab.op}/layout`, { data: { folded: [`network:${lab.networks.branchA}`] } });
  await visitCanvas(page, lab, "topology?view=2d");
  await clickOnCanvas(page, `network:${lab.networks.branchA}`);
  await page.getByRole("button", { name: "Unfold", exact: true }).click();
  await expect.poll(async () => (await saved(request, lab)).folded).toEqual([]);
});
