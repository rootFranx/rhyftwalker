import type { Page } from "@playwright/test";
import { expect, test, visitCanvas, type Lab } from "./lab";

const shot = (name: string) => ({ path: `test-results/shots/${name}.png` });
const HOSTS = 2_000;
const NETWORKS = 40;
const id = (kind: number, index: number) => `${String(kind).padStart(8, "0")}-0000-4000-8000-${String(index).padStart(12, "0")}`;

/** Two thousand hosts, answered in place of the backend: drawing them is what is measured here. */
async function pretend(page: Page, op: string) {
  const at = "2026-01-10T09:00:00Z";
  const known = { evidence_source: "manual", review_status: "confirmed", confirmed_fields: [], last_observed_at: null, is_stale: false, created_at: at, updated_at: at };
  const hosts = Array.from({ length: HOSTS }, (_, i) => ({
    id: id(1, i), operation_id: op, hostname: i === 0 ? "operator" : i <= NETWORKS ? `pivot-${i}` : `host-${i}`, observed_name: null,
    primary_role: i === 0 ? "operator" : i <= NETWORKS ? "pivot" : "target", is_important: false, ...known,
  }));
  const networks = Array.from({ length: NETWORKS }, (_, i) => ({ id: id(2, i), operation_id: op, cidr: `10.${i}.0.0/16`, label: `site ${i}`, is_target_scope: false, ...known }));
  const attach = (host: number, network: number, n: number) => ({ id: id(3, n), host_id: id(1, host), network_id: id(2, network), ip_address: `10.${network}.${host >> 8}.${host & 255}`, interface_name: "eth0", mac_address: null, ...known });
  const interfaces = hosts.slice(1).map((_, i) => attach(i + 1, i % NETWORKS, i));
  for (let i = 1; i < NETWORKS; i++) interfaces.push(attach(i, i, HOSTS + i));
  const tunnels = Array.from({ length: NETWORKS }, (_, i) => ({
    id: id(4, i), operation_id: op, tunnel_type: "socks", technology: "chisel", source_host_id: id(1, i >> 2), target_host_id: id(1, i + 1),
    state: "connected", state_updated_at: at, last_verified_at: null, listener_port: 1080, listener_protocol: "tcp", listener_address: null, forwards_to: null, ...known,
  }));
  for (const [path, body] of Object.entries({ hosts, networks, "network-interfaces": interfaces, tunnels })) {
    await page.route((url) => url.pathname === `/api/v1/${path}`, (route) => route.fulfill({ json: body, headers: { "Access-Control-Allow-Origin": "*" } }));
  }
}

async function open(page: Page, lab: Lab, path: string) {
  await pretend(page, lab.op);
  const start = Date.now();
  await visitCanvas(page, lab, path);
  return Date.now() - start;
}

/** How long the slowest of ten frames took while turning. */
const frames = (page: Page) => page.evaluate(() => Array.from({ length: 10 }, () => window.__RHYFT_E2E__!.timeFrame!()).sort((a, b) => a - b));

test("3D: two thousand hosts open folded, unfold, and stay workable", async ({ page, lab }, info) => {
  const opened = await open(page, lab, "topology");
  await expect(page.getByText("49 hosts folded").first()).toBeVisible();
  await page.waitForTimeout(500);
  await page.screenshot(shot("large-3d-folded"));
  const folded = await frames(page);

  await page.getByText("Arrange", { exact: true }).click();
  const start = Date.now();
  await page.getByRole("button", { name: "Unfold all" }).click();
  await expect(page.getByText(/0 of 40 folded/)).toBeVisible();
  await page.evaluate(() => new Promise(requestAnimationFrame));
  const unfolding = Date.now() - start;
  await page.getByRole("button", { name: "Fit" }).click();
  await page.waitForTimeout(1500);
  await page.screenshot(shot("large-3d"));
  const unfolded = await frames(page);
  const labels = await page.locator(".canvas-labels > div").count();
  const result = { opened, folded: folded[5], unfolding, unfolded: unfolded[5], slowest: unfolded[9], labels };
  info.annotations.push({ type: "measured", description: JSON.stringify(result) });
  console.log("large 3D, ms:", JSON.stringify(result));
  expect(labels).toBeLessThanOrEqual(150);
  // Far more than it takes, also here without a graphics card.
  expect(opened).toBeLessThan(15_000);
  expect(unfolding).toBeLessThan(5_000);
  expect(unfolded[5]).toBeLessThan(400);

  // One of them can still be found and looked at.
  await page.getByRole("searchbox").fill("host-1234");
  await page.getByRole("button", { name: /^host-1234/ }).click();
  await expect(page.locator(".canvas-labels").getByText("host-1234", { exact: true })).toBeVisible();
  await page.waitForTimeout(900);
  await page.screenshot(shot("large-3d-found"));
});

test("2D: two thousand hosts can be shown and searched", async ({ page, lab }) => {
  const opened = await open(page, lab, "topology?view=2d");
  await page.getByText("Arrange", { exact: true }).click();
  const start = Date.now();
  await page.getByRole("button", { name: "Unfold all" }).click();
  await expect(page.getByText(/0 of 40 folded/)).toBeVisible();
  await page.evaluate(() => new Promise(requestAnimationFrame));
  const unfolding = Date.now() - start;
  console.log("large 2D, ms:", JSON.stringify({ opened, unfolding }));
  expect(unfolding).toBeLessThan(8_000);
  await page.getByRole("button", { name: "Fit" }).click();
  await page.waitForTimeout(600);
  await page.screenshot(shot("large-2d"));
  await page.getByRole("searchbox").fill("host-1234");
  await page.getByRole("button", { name: /^host-1234/ }).click();
  await expect(page.locator(".canvas-labels").getByText("host-1234", { exact: true })).toBeVisible();
  await page.waitForTimeout(500);
  await page.screenshot(shot("large-2d-found"));
});
