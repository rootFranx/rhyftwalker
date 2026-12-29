import { clickOnCanvas, expect, test, visit, visitCanvas } from "./lab";

const shot = (name: string) => ({ path: `test-results/shots/${name}.png` });

test("Overview summarises reach and weak points", async ({ page, lab }) => {
  await visit(page, lab, "overview");
  await expect(page.getByText("7 hosts, 3 networks, 9 tunnels and 4 dependencies recorded")).toBeVisible();
  // The tunnel to files-01 is down and the unnamed host has none, but both are on a pivot's network.
  await expect(page.getByText("6 of 6 other hosts")).toBeVisible();
  await expect(page.getByText("Tunnel db-01 → dc-01")).toBeVisible();
  await page.screenshot({ ...shot("overview"), fullPage: true });
});

test("Hosts shows a full record", async ({ page, lab }) => {
  await visit(page, lab, "hosts");
  await page.getByRole("button", { name: /pivot-01/ }).click();
  await expect(page.getByRole("heading", { name: "pivot-01" })).toBeVisible();
  await expect(page.getByRole("cell", { name: "192.168.1.2", exact: true })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Complete routes to 5 of 6 other hosts" })).toBeVisible();
  // Nobody recorded which port the tunnel back to the operator opens, or for what.
  await expect(page.getByText("Single port only: 1")).toBeVisible();
  await page.getByText("Single port only: 1").scrollIntoViewIfNeeded();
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
  await expect(page.getByText("operator-01 has complete routes to 6 of 6 other hosts")).toBeVisible();
  await page.getByRole("button", { name: "Trace to dc-01" }).click();
  await expect(page.getByText(/^\d routes from operator-01 to dc-01$/)).toBeVisible();
  await expect(page.getByRole("cell", { name: /Host\s*db-01/ })).toBeVisible();
  await page.screenshot({ ...shot("routes"), fullPage: true });
  await page.getByRole("link", { name: "Show on topology", exact: true }).nth(1).click();
  await expect(page.getByRole("button", { name: /Route 2/ })).toHaveAttribute("aria-pressed", "true");
});

test("Route Intelligence answers every meaning of an address, and says why one cannot be reached", async ({ page, lab }) => {
  await visit(page, lab, `routes?from=${lab.hosts.operator}`);
  // The same address is files-01 behind one pivot and db-01 behind the other.
  await page.getByLabel("Destination by name, address or range").fill("192.168.1.20");
  await page.getByRole("button", { name: "Trace", exact: true }).click();
  await expect(page.getByText(/192\.168\.1\.20 fits 2 records/)).toBeVisible();
  await expect(page.getByRole("region", { name: /files-01 on branch A/ }).getByText("route recorded").first()).toBeVisible();
  await expect(page.getByRole("region", { name: /db-01 on branch B/ })).toBeVisible();
  await page.screenshot({ ...shot("routes-ambiguous"), fullPage: true });

  await page.getByLabel("From", { exact: true }).selectOption({ label: "files-01" });
  await page.getByLabel("to", { exact: true }).selectOption({ label: "dc-01" });
  await expect(page.getByText("No recorded route from files-01 to dc-01")).toBeVisible();
  await page.screenshot({ ...shot("routes-none"), fullPage: true });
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
  expect([...hosts].sort()).toEqual(["127.0.0.1:18080", "127.0.0.1:4173"]);
});

test("every workspace fits a narrow screen", async ({ page, lab }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  for (const name of ["overview", "topology?view=2d", "hosts", "tunnels", "routes", "dependencies", "events", "discovery", "discovery?tab=scan", "discovery?tab=interfaces", "discovery?tab=tools"]) {
    await visit(page, lab, name);
    await expect(page.getByRole("navigation", { name: "Workspaces" })).toBeVisible();
    // The live connection never goes idle, so wait for what is read instead.
    await expect(page.getByRole("status", { name: "Live updates" })).toHaveText("Live");
    await expect(page.getByText(/^(Loading|Counting|Reading)/)).toHaveCount(0);
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth - innerWidth);
    expect(overflow, name).toBeLessThanOrEqual(0);
    await page.screenshot(shot(`narrow-${name.split("?")[0]}`));
  }
});
