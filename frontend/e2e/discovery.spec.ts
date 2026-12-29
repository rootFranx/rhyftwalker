import { API, clickOnCanvas, expect, test, visit, visitCanvas } from "./lab";

const shot = (name: string) => ({ path: `test-results/shots/${name}.png` });

test("a range is authorised, scanned, and what answered is reviewed", async ({ page, lab }) => {
  await visit(page, lab, "discovery?tab=scan");
  await expect(page.getByText("No range is authorised")).toBeVisible();
  await page.getByRole("button", { name: "Authorise a range" }).click();
  const dialog = page.getByRole("dialog");
  // The suite's own Docker network. Its gateway is the machine running Docker, so it is left alone.
  await dialog.getByLabel("Range", { exact: true }).fill("10.213.77.0/28");
  await dialog.getByLabel("Label").fill("suite containers");
  await dialog.getByLabel("Never contact").fill("10.213.77.1");
  await dialog.getByRole("checkbox", { name: /I am authorised/ }).check();
  await page.screenshot(shot("discovery-scope"));
  await dialog.getByRole("button", { name: "Authorise range" }).click();

  await page.getByRole("button", { name: "Set up a scan" }).click();
  await page.getByLabel("Ports").fill("5432, 8000");
  await page.getByLabel("Connections a second").fill("8");
  await page.getByRole("button", { name: "Scan 10.213.77.0/28" }).click();
  await expect(page.getByRole("progressbar")).toBeVisible();
  await page.screenshot(shot("discovery-running"));
  await expect(page.getByText(/^\d+ of 13 addresses answered/)).toBeVisible({ timeout: 40_000 });
  await page.screenshot(shot("discovery-scans"));

  await page.getByRole("button", { name: "Review", exact: true }).click();
  await expect(page.getByText("10.213.77.10", { exact: true }).first()).toBeVisible();
  await expect(page.getByText("10.213.77.1", { exact: true })).toHaveCount(0);
  await page.screenshot(shot("discovery-review"));
  await page.getByRole("checkbox", { name: /Choose all/ }).check();
  await page.getByRole("button", { name: "Accept", exact: true }).click();
  await expect(page.getByText("Nothing is waiting for review")).toBeVisible();
});

test("the authorisation box stays where it is while the ranges are typed and checked", async ({ page, lab, request }) => {
  await request.patch(`${API}/operations/${lab.op}`, { data: { included_ranges: ["10.213.77.0/28"], excluded_ranges: ["10.213.77.2"] } });
  // Slow enough that every answer arrives while someone is moving on.
  await page.route("**/scope/check*", async (route) => {
    await new Promise((done) => setTimeout(done, 300));
    await route.continue().catch(() => undefined);
  });
  await visit(page, lab, "discovery?tab=scan");
  await page.getByRole("button", { name: "Authorise a range" }).click();
  const dialog = page.getByRole("dialog");
  const box = dialog.getByRole("checkbox", { name: /I am authorised/ });
  const button = dialog.getByRole("button", { name: "Authorise range" });
  const answer = dialog.getByRole("status");
  const places = async () => [(await box.boundingBox())!.y, (await button.boundingBox())!.y];
  const start = await places();
  const range = dialog.getByLabel("Range", { exact: true });
  const never = dialog.getByLabel("Never contact");
  await range.fill("10.213.77.0/28");
  expect(await places()).toEqual(start);

  // Pressing the mouse leaves the field, which asks again. Letting go has to find the same box.
  for (const [exclusions, checked] of [["10.213.77.1", true], ["10.213.77.3", false], ["", true]] as const) {
    await never.click();
    await never.fill("");
    if (exclusions) await never.pressSequentially(exclusions);
    const { x, y, width, height } = (await box.boundingBox())!;
    await page.mouse.move(x + width / 2, y + height / 2);
    await page.mouse.down();
    await page.waitForTimeout(100); // as long as a person takes
    expect(await places()).toEqual(start);
    await page.mouse.up();
    await expect(box).toBeChecked({ checked });
    await expect(answer).toContainText("would be contacted");
    expect(await places()).toEqual(start);
  }
  // Nor does a refusal move anything, and it still refuses.
  await range.fill("192.168.0.0/24");
  await never.click();
  await expect(answer).toContainText("This would be refused");
  expect(await places()).toEqual(start);
  await page.screenshot(shot("scan-form-refused"));
});

test("a scan can be stopped", async ({ page, lab }) => {
  await visit(page, lab, "discovery?tab=scan");
  await page.getByRole("button", { name: "Authorise a range" }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByLabel("Range", { exact: true }).fill("10.213.77.0/28");
  await dialog.getByLabel("Never contact").fill("10.213.77.1");
  await dialog.getByRole("checkbox", { name: /I am authorised/ }).check();
  await dialog.getByRole("button", { name: "Authorise range" }).click();
  await page.getByRole("button", { name: "Set up a scan" }).click();
  await page.getByLabel("Connections a second").fill("1");
  await page.getByRole("button", { name: "Scan 10.213.77.0/28" }).click();
  await page.getByRole("button", { name: "Stop", exact: true }).click();
  await expect(page.getByText("Stopped")).toBeVisible();
});

test("the collector's file can be imported, and importing it again adds nothing", async ({ page, lab, request }) => {
  await visit(page, lab, "discovery?tab=interfaces");
  const report = {
    format: "rhyftwalker-interfaces/1",
    collected_at: new Date().toISOString(),
    platform: "Linux",
    machine_id: "suite-build-03",
    hostname: "build-03",
    interfaces: [
      { name: "eth0", mac: "00:1b:21:00:00:07", addresses: ["10.90.0.7/24"] },
      { name: "eth1", mac: "00:1b:21:00:00:08", addresses: ["10.91.0.7/24"] },
    ],
    routes: [
      { destination: "0.0.0.0/0", gateway: "10.90.0.1", interface: "eth0", metric: 100 },
      { destination: "10.92.0.0/16", gateway: "10.91.0.1", interface: "eth1", metric: null },
    ],
  };
  const file = { name: "interfaces.json", mimeType: "application/json", buffer: Buffer.from(JSON.stringify(report)) };
  await page.getByLabel("Import the result").setInputFiles(file);
  await page.getByRole("button", { name: "Import", exact: true }).click();
  await expect(page.getByText(/Records: \d+ new/)).toBeVisible();
  await page.getByRole("button", { name: "Import", exact: true }).click();
  await expect(page.getByText(/Records: \d+ as before\./)).toBeVisible();
  await page.screenshot(shot("discovery-interfaces"));
  const hosts = await (await request.get(`${API}/hosts?operation_id=${lab.op}`)).json();
  expect(hosts.filter((host: { hostname: string }) => host.hostname === "build-03")).toHaveLength(1);

  await visit(page, lab, "hosts");
  await page.getByRole("button", { name: /build-03/ }).click();
  await expect(page.getByRole("cell", { name: "10.92.0.0/16", exact: true })).toBeVisible();
  await page.screenshot({ ...shot("host-discovered"), fullPage: true });
});

test("a connected tool's tunnel appears on the open topology and follows its state", async ({ page, lab, request }) => {
  const control = API.replace(/\/\/.*/, "//simulated-ligolo:8080/running");
  await request.post(control, { data: true });
  await visit(page, lab, "discovery?tab=tools");
  await page.getByRole("button", { name: "Connect a tool" }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByLabel("Address", { exact: true }).fill("http://simulated-ligolo:8080");
  await dialog.getByLabel("Proxy runs on").selectOption({ label: "operator-01" });
  await dialog.getByLabel("Password file").selectOption("ligolo-password");
  await dialog.getByLabel("Check every").fill("3600");
  await page.screenshot(shot("tools-form"));
  await dialog.getByRole("button", { name: "Connect", exact: true }).click();
  await page.getByRole("button", { name: "Check now" }).click();
  await expect(page.getByText("answering", { exact: true })).toBeVisible();
  await page.screenshot(shot("tools"));

  await visitCanvas(page, lab, "topology");
  await page.waitForTimeout(500);
  await page.screenshot(shot("topology-3d-discovered"));
  const [integration] = await (await request.get(`${API}/integrations?operation_id=${lab.op}`)).json();
  await request.post(control, { data: false });
  await request.post(`${API}/integrations/${integration.id}/check`);
  const news = page.getByRole("status", { name: "Changes since you opened this page" });
  await expect(news.getByText("operator-01 → edge-07 is now disconnected")).toBeVisible({ timeout: 25_000 });
  await page.waitForTimeout(150);
  await page.screenshot(shot("topology-3d-news"));
  await news.getByRole("button", { name: /now disconnected/ }).click();
  const panel = page.getByRole("complementary", { name: "Selected object" });
  await expect(panel.getByText(/Reported by Ligolo-ng/)).toBeVisible();
  await panel.getByRole("button", { name: "Accept" }).click();
  await expect(panel.getByText("confirmed")).toBeVisible();
  await page.screenshot(shot("topology-3d-evidence"));
});

test("3D: kinds, states and single segments can be hidden and brought back in place", async ({ page, lab }) => {
  await visitCanvas(page, lab, "topology");
  const at = (id: string) => page.evaluate((key) => window.__RHYFT_E2E__!.screenPosition!(key), id);
  // The line that tells of the lost tunnel makes the canvas smaller, and it fits itself again.
  await expect(page.getByRole("button", { name: "Acknowledge", exact: true })).toBeVisible();
  await page.waitForTimeout(500);
  const before = await at(`network:${lab.networks.dmz}`);
  await page.getByText("Filter", { exact: true }).click();
  await page.screenshot(shot("topology-3d-filter"));
  await page.getByRole("checkbox", { name: "Networks" }).uncheck();
  await page.getByRole("checkbox", { name: "Disconnected" }).uncheck();
  await expect.poll(() => at(`network:${lab.networks.dmz}`)).toBeNull();
  await expect.poll(() => at(`tunnel:${lab.tunnels.files}`)).toBeNull();
  await expect.poll(() => at(`tunnel:${lab.tunnels.chisel}`)).not.toBeNull();
  await page.getByRole("button", { name: "Show everything" }).click();
  await expect.poll(() => at(`network:${lab.networks.dmz}`)).toEqual(before);
  await page.getByText("Filter", { exact: true }).click();

  await clickOnCanvas(page, `network:${lab.networks.dmz}`);
  await page.getByRole("button", { name: "Hide segment" }).click();
  await expect.poll(() => at(`network:${lab.networks.dmz}`)).toBeNull();
  await expect.poll(() => at(`network:${lab.networks.branchA}`)).not.toBeNull();
});

test("with reduced motion nothing on the topology moves by itself", async ({ page, lab }) => {
  await page.emulateMedia({ reducedMotion: "reduce" });
  await visitCanvas(page, lab, "topology");
  const canvas = page.locator("[data-testid=topology-3d] canvas").first();
  // The strip about the lab's lost tunnel takes some of the height.
  await expect(page.getByRole("alert")).toBeVisible();
  await page.waitForTimeout(500);
  const first = await canvas.screenshot();
  await page.waitForTimeout(700);
  expect((await canvas.screenshot()).equals(first)).toBe(true);
});

test("3D: a topology of 250 hosts draws, settles and can still be searched", async ({ page, request }) => {
  const post = async (path: string, data: object) => (await (await request.post(`${API}${path}`, { data })).json()).id as string;
  const op = await post("/operations", { name: "Large" });
  const operator = await post("/hosts", { operation_id: op, hostname: "kali", primary_role: "operator" });
  await Promise.all(
    Array.from({ length: 10 }, async (_, n) => {
      const network = await post("/networks", { operation_id: op, cidr: `10.${n}.0.0/24` });
      const pivot = await post("/hosts", { operation_id: op, hostname: `pivot-${n}`, primary_role: "pivot" });
      await post("/network-interfaces", { host_id: pivot, network_id: network, ip_address: `10.${n}.0.1` });
      await post("/tunnels", { operation_id: op, source_host_id: operator, target_host_id: pivot, technology: "manual", tunnel_type: "socks" });
      for (let i = 2; i <= 25; i++) {
        const host = await post("/hosts", { operation_id: op, hostname: `srv-${n}-${i}`, primary_role: "target" });
        await post("/network-interfaces", { host_id: host, network_id: network, ip_address: `10.${n}.0.${i}` });
      }
    }),
  );
  await page.addInitScript(() => {
    window.__RHYFT_E2E__ = {};
  });
  await page.goto(`/operations/${op}/topology`);
  await page.waitForFunction(() => window.__RHYFT_E2E__?.settled, undefined, { timeout: 45_000 });
  await page.screenshot(shot("topology-3d-large"));
  await page.getByRole("searchbox").fill("srv-7-19");
  await page.getByRole("button", { name: /srv-7-19/ }).click();
  await expect(page.getByRole("complementary", { name: "Selected object" }).getByRole("heading", { name: "srv-7-19" })).toBeVisible();
});
