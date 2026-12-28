import { clickOnCanvas, expect, test, visitCanvas } from "./lab";

const shot = (name: string) => ({ path: `test-results/shots/${name}.png` });

test("without WebGL the topology is fully usable in 2D", async ({ page, lab }) => {
  await visitCanvas(page, lab, "topology");
  expect(await page.evaluate(() => document.createElement("canvas").getContext("webgl2"))).toBeNull();
  await expect(page.getByText(/WebGL is not available/)).toBeVisible();
  await page.screenshot(shot("topology-2d"));

  const inspector = page.getByRole("complementary", { name: "Selected object" });
  for (const id of [lab.tunnels.chisel, lab.tunnels.ligolo, lab.tunnels.reverse]) {
    await clickOnCanvas(page, `tunnel:${id}`);
    await expect(inspector.getByText(id, { exact: true })).toBeVisible();
  }
  await page.getByLabel("From").selectOption({ label: "operator-01" });
  await page.getByLabel("to", { exact: true }).selectOption({ label: "dc-01" });
  await expect(page.getByRole("button", { name: "Route 1", exact: true })).toBeVisible();
  await page.getByRole("checkbox", { name: "Single points of failure" }).check();
  await expect(page.getByText("2 found")).toBeVisible();
  // The open side panel must not push any part of the graph out of view.
  const canvas = (await page.getByTestId("graph-2d").boundingBox())!;
  for (const id of Object.values(lab.hosts)) {
    const at = await page.evaluate((key) => window.__RHYFT_E2E__!.screenPosition!(key), `host:${id}`);
    expect(at!.x).toBeGreaterThan(canvas.x);
    expect(at!.x).toBeLessThan(canvas.x + canvas.width);
  }
  await page.screenshot(shot("topology-2d-spof"));
});
