import { clickOnCanvas, expect, test, visit, visitCanvas } from "./lab";

const shot = (name: string) => ({ path: `test-results/shots/${name}.png` });

test("Overview summarises reach and weak points", async ({ page, lab }) => {
  await visit(page, lab, "overview");
  await expect(page.getByText("7 hosts, 3 networks, 9 tunnels and 4 dependencies recorded")).toBeVisible();
  // files-01 sits behind a disconnected tunnel, and the unnamed host has none.
  await expect(page.getByText("4 of 6 other hosts")).toBeVisible();
  await expect(page.getByText("Tunnel db-01 → dc-01")).toBeVisible();
  await page.screenshot({ ...shot("overview"), fullPage: true });
});

test("Hosts shows a full record", async ({ page, lab }) => {
  await visit(page, lab, "hosts");
  await page.getByRole("button", { name: /pivot-01/ }).click();
  await expect(page.getByRole("heading", { name: "pivot-01" })).toBeVisible();
  await expect(page.getByRole("cell", { name: "192.168.1.2", exact: true })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Reaches 4 of 6 other hosts" })).toBeVisible();
  await page.screenshot(shot("hosts"));
});

test("Tunnels groups the parallel ones", async ({ page, lab }) => {
  await visit(page, lab, `tunnels?sel=tunnel:${lab.tunnels.chisel}`);
  await expect(page.getByText("(3 parallel)")).toBeVisible();
  await expect(page.getByText(lab.tunnels.chisel)).toBeVisible();
  await page.screenshot(shot("tunnels"));
});

test("Route Intelligence ranks alternatives and carries one to the topology", async ({ page, lab }) => {
  await visit(page, lab, "routes");
  await page.getByLabel("From").selectOption({ label: "operator-01" });
  await expect(page.getByText("operator-01 reaches 4 of 6 other hosts")).toBeVisible();
  await page.getByRole("button", { name: "Trace to dc-01" }).click();
  await expect(page.getByText("2 routes from operator-01 to dc-01")).toBeVisible();
  await expect(page.getByRole("cell", { name: /Host\s*db-01/ })).toBeVisible();
  await page.screenshot(shot("routes"));
  await page.getByRole("link", { name: "Show on topology" }).nth(1).click();
  await expect(page.getByRole("button", { name: /Route 2/ })).toHaveAttribute("aria-pressed", "true");
});

test("Events shows the late report was not applied", async ({ page, lab }) => {
  await visit(page, lab, "events");
  const late = page.getByRole("button", { name: /late notes\. Not applied: a newer report says connected/ });
  await late.click();
  await expect(page.getByText('"applied": false')).toBeVisible();
  await page.screenshot(shot("events"));
});

test("Dependencies follows a failure from a click on the diagram", async ({ page, lab }) => {
  await visitCanvas(page, lab, "dependencies");
  await clickOnCanvas(page, `tunnel:${lab.tunnels.chisel}`);
  await expect(page.getByRole("heading", { name: "3 more tunnels go down" })).toBeVisible();
  await expect(page.getByText("Not drawn: 3 tunnels have no recorded dependency.")).toBeVisible();
  await page.screenshot(shot("dependencies"));
});

test("only bundled fonts are used and nothing is fetched from elsewhere", async ({ page, lab }) => {
  const hosts = new Set<string>();
  page.on("request", (request) => hosts.add(new URL(request.url()).host));
  await visit(page, lab, "overview");
  await expect(page.getByText("Needs attention")).toBeVisible();
  const loaded = await page.evaluate(async () => {
    await document.fonts.ready;
    return [...document.fonts].filter((font) => font.status === "loaded").map((font) => font.family);
  });
  expect(new Set(loaded.map((name) => name.replaceAll('"', "")))).toEqual(new Set(["IBM Plex Sans", "IBM Plex Mono"]));
  expect([...hosts].sort()).toEqual(["localhost:18080", "localhost:4173"]);
});

test("every workspace fits a narrow screen", async ({ page, lab }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  for (const name of ["overview", "topology?view=2d", "hosts", "tunnels", "routes", "dependencies", "events", "discovery", "discovery?tab=scan", "discovery?tab=interfaces", "discovery?tab=tools"]) {
    await visit(page, lab, name);
    await expect(page.getByRole("navigation", { name: "Workspaces" })).toBeVisible();
    await page.waitForLoadState("networkidle");
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth - innerWidth);
    expect(overflow, name).toBeLessThanOrEqual(0);
    await page.screenshot(shot(`narrow-${name.split("?")[0]}`));
  }
});
