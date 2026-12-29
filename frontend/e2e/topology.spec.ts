import { clickOnCanvas, expect, test, visitCanvas } from "./lab";

const panel = { name: "Selected object" };
const shot = (name: string) => ({ path: `test-results/shots/${name}.png` });

test("3D: hosts, networks and each parallel tunnel can be clicked", async ({ page, lab }) => {
  await visitCanvas(page, lab, "topology");
  await expect(page.getByTestId("topology-3d")).toBeVisible();
  await page.screenshot(shot("topology-3d"));
  const inspector = page.getByRole("complementary", panel);
  const targets = [
    `host:${lab.hosts.db}`,
    `network:${lab.networks.branchB}`,
    `tunnel:${lab.tunnels.chisel}`,
    `tunnel:${lab.tunnels.ligolo}`,
    `tunnel:${lab.tunnels.reverse}`,
  ];
  for (const target of targets) {
    // Depth means something can pass in front. Then do what a person does: rotate and click again.
    await expect(async () => {
      await clickOnCanvas(page, target);
      try {
        await expect(inspector.getByText(target.split(":")[1], { exact: true })).toBeVisible({ timeout: 2_000 });
      } catch (error) {
        await page.mouse.move(700, 820);
        await page.mouse.down();
        await page.mouse.move(760, 790, { steps: 5 });
        await page.mouse.up();
        await page.waitForTimeout(500);
        throw error;
      }
    }).toPass({ timeout: 30_000 });
    await page.waitForTimeout(400);
    await page.screenshot(shot(`topology-3d-${target.split(":")[0]}`));
    await page.getByRole("button", { name: "Close" }).click();
    await page.waitForTimeout(400);
  }
});

test("3D: parallel tunnels stay visible while something is selected", async ({ page, lab }) => {
  await visitCanvas(page, lab, "topology");
  await clickOnCanvas(page, `host:${lab.hosts.dc}`);
  await page.waitForTimeout(800);
  for (const id of [lab.tunnels.chisel, lab.tunnels.ligolo, lab.tunnels.reverse]) {
    const at = await page.evaluate((key) => window.__RHYFT_E2E__!.screenPosition!(key), `tunnel:${id}`);
    const clip = { x: at!.x - 4, y: at!.y - 4, width: 8, height: 8 };
    const image = (await page.screenshot({ clip })).toString("base64");
    const brightest = await page.evaluate(async (data) => {
      const bitmap = await createImageBitmap(new Blob([Uint8Array.from(atob(data), (c) => c.charCodeAt(0))]));
      const context = new OffscreenCanvas(bitmap.width, bitmap.height).getContext("2d")!;
      context.drawImage(bitmap, 0, 0);
      return Math.max(...context.getImageData(0, 0, bitmap.width, bitmap.height).data.filter((_, i) => i % 4 === 0));
    }, image);
    expect(brightest, `tunnel ${id} is drawn`).toBeGreaterThan(60);
  }
});

test("3D: rotating and zooming move the view", async ({ page, lab }) => {
  await visitCanvas(page, lab, "topology");
  const where = () => page.evaluate((id) => window.__RHYFT_E2E__!.screenPosition!(id), `host:${lab.hosts.dc}`);
  const start = await where();
  await page.mouse.move(600, 750);
  await page.mouse.down();
  await page.mouse.move(800, 650, { steps: 8 });
  await page.mouse.up();
  await expect.poll(where).not.toEqual(start);
  const rotated = await where();
  await page.getByRole("button", { name: "Zoom in" }).click();
  await expect.poll(where).not.toEqual(rotated);
});

test("3D: route, single points of failure and impact are highlighted", async ({ page, lab }) => {
  await visitCanvas(page, lab, `topology?from=${lab.hosts.operator}&to=${lab.hosts.dc}`);
  await expect(page.getByRole("button", { name: "Route 1", exact: true })).toHaveAttribute("aria-pressed", "true");
  await page.waitForTimeout(800);
  await page.screenshot(shot("topology-3d-route"));
  await page.getByRole("checkbox", { name: "Single points of failure" }).check();
  // db-01, and the db-01 to dc-01 tunnel.
  await expect(page.getByText("2 found")).toBeVisible();
  await page.waitForTimeout(800);
  await page.screenshot(shot("topology-3d-spof"));
});

test("3D: a route over a network, and a blocked one, are drawn as recorded", async ({ page, lab }) => {
  await visitCanvas(page, lab, `topology?from=${lab.hosts.operator}&to=${lab.hosts.files}`);
  const panel = page.getByRole("complementary", { name: "Route" });
  await expect(panel.getByText(/pivot-01 is attached to branch A/)).toBeVisible();
  await page.waitForTimeout(1500);
  await page.screenshot(shot("topology-3d-network-route"));
  await page.getByRole("button", { name: /^Blocked 1/ }).click();
  await expect(panel.getByText("no route")).toBeVisible();
  await page.waitForTimeout(800);
  await page.screenshot(shot("topology-3d-blocked"));
});

test("losing the GPU mid-session switches to 2D and keeps the selection", async ({ page, lab }) => {
  await visitCanvas(page, lab, `topology?sel=host:${lab.hosts.db}`);
  await page.evaluate(() => {
    const canvas = document.querySelector<HTMLCanvasElement>("[data-testid=topology-3d] canvas")!;
    canvas.getContext("webgl2")!.getExtension("WEBGL_lose_context")!.loseContext();
  });
  await expect(page.getByTestId("graph-2d")).toBeVisible();
  await expect(page.getByRole("complementary", panel).getByRole("heading", { name: "db-01" })).toBeVisible();
});

test("search reaches an object without touching the canvas", async ({ page, lab }) => {
  await visitCanvas(page, lab, "topology");
  await page.getByRole("searchbox").fill("192.168.1.77");
  await page.keyboard.press("Tab");
  await page.keyboard.press("Enter");
  await expect(page.getByRole("complementary", panel).getByText(lab.hosts.unnamed, { exact: true })).toBeVisible();
});

test("leaving the topology lets go of everything it used", async ({ page, lab }) => {
  const warnings: string[] = [];
  page.on("console", (message) => /WebGL contexts/.test(message.text()) && warnings.push(message.text()));
  await visitCanvas(page, lab, "topology");
  const devtools = await page.context().newCDPSession(page);
  await devtools.send("Performance.enable");
  const inUse = async () => {
    await devtools.send("HeapProfiler.collectGarbage");
    const { metrics } = await devtools.send("Performance.getMetrics");
    const of = (name: string) => metrics.find((metric) => metric.name === name)!.value;
    return { nodes: of("Nodes"), listeners: of("JSEventListeners") };
  };
  const menu = page.getByRole("navigation").first();
  const visit = async () => {
    await menu.getByRole("link", { name: "Topology" }).click();
    await page.getByTestId("topology-3d").locator("canvas").first().waitFor();
    await page.waitForTimeout(300);
    await menu.getByRole("link", { name: "Hosts" }).click();
    await page.waitForTimeout(200);
  };
  await visit();
  await visit();
  const before = await inUse();
  // More than the sixteen contexts a browser allows at once.
  for (let i = 0; i < 18; i++) await visit();
  const after = await inUse();
  expect(warnings).toEqual([]);
  expect(after.listeners - before.listeners).toBeLessThan(10);
  expect(after.nodes - before.nodes).toBeLessThan(100);
});
