import type { APIRequestContext, Page } from "@playwright/test";
import { API, expect, test, visit } from "./lab";

const shot = (name: string) => ({ path: `test-results/shots/${name}.png` });
const live = (page: Page) => page.getByRole("status", { name: "Live updates" });

async function post(api: APIRequestContext, path: string, data: object) {
  const response = await api.post(`${API}${path}`, { data });
  expect(response.ok(), `${path}: ${await response.text()}`).toBe(true);
  return response.json();
}
async function report(api: APIRequestContext, tunnel: string, state: string) {
  const response = await api.patch(`${API}/tunnels/${tunnel}/state`, { data: { state, reporter: "lead" } });
  expect(response.ok()).toBe(true);
}

/** Presses the button of a piece of advice and saves the form it opens. */
async function follow(page: Page, advice: string, fill: () => Promise<void>, save: RegExp) {
  await page.getByRole("button", { name: advice }).first().click();
  const dialog = page.getByRole("dialog");
  await fill();
  await dialog.getByRole("button", { name: save }).click();
  await expect(dialog).toBeHidden();
}

test("a tunnel and a route recorded by hand give a complete, explained route", async ({ page }) => {
  await page.goto("/");
  await page.getByLabel("Name", { exact: true }).fill(`By hand ${Date.now()}`);
  await page.getByText("Engagement details").click();
  await page.getByLabel("Client").fill("Northwind");
  await page.getByLabel("Included ranges").fill("10.0.0.0/8");
  await page.screenshot({ ...shot("operation-engagement"), fullPage: true });
  await page.getByRole("button", { name: "Create operation" }).click();
  await expect(page.getByRole("region", { name: "Engagement" }).getByText("Northwind")).toBeVisible();

  const dialog = page.getByRole("dialog");
  const record = async (kind: string, fill: () => Promise<void>) => {
    await page.locator("summary", { hasText: "Record" }).click();
    await page.getByRole("button", { name: kind, exact: true }).click();
    await fill();
    await dialog.getByRole("button", { name: /^Record/ }).click();
    await expect(dialog).toBeHidden();
  };
  await record("Network", async () => {
    await dialog.getByLabel("CIDR").fill("10.5.0.0/24");
    await dialog.getByLabel("Label").fill("servers");
  });
  for (const [name, role, address] of [["kali", "operator", ""], ["jump", "pivot", "10.5.0.2"], ["vault", "target", "10.5.0.9"]]) {
    await record("Host", async () => {
      await dialog.getByLabel("Hostname").fill(name);
      await dialog.getByLabel("Role", { exact: true }).selectOption(role);
      if (address) {
        await dialog.getByLabel("IP address").fill(address);
        await dialog.getByLabel("Network").selectOption({ label: "servers (10.5.0.0/24)" });
      }
    });
  }
  await record("Tunnel", async () => {
    await dialog.getByLabel("Source host").selectOption({ label: "kali" });
    await dialog.getByLabel("Technology").selectOption("ligolo");
    await dialog.getByLabel("Type").selectOption("other");
    await dialog.getByLabel("Target host").selectOption({ label: "jump" });
  });

  // The analysis says that nothing leads into the tunnel, and its advice fixes just that.
  await page.getByRole("link", { name: "Route Intelligence" }).click();
  await page.getByLabel("From", { exact: true }).selectOption({ label: "kali" });
  await page.getByLabel("to", { exact: true }).selectOption({ label: "vault" });
  await expect(page.getByRole("button", { name: "Record the route" }).first()).toBeVisible();
  await page.screenshot({ ...shot("route-advice"), fullPage: true });
  await follow(
    page,
    "Record the route",
    async () => {
      await expect(dialog.getByLabel("On host")).toHaveValue(/.+/);
      await expect(dialog.getByLabel("Destination")).toHaveValue("10.5.0.0/24");
      await expect(dialog.getByLabel("Tunnel")).toHaveValue(/.+/);
      await page.screenshot(shot("route-form"));
    },
    /^Record route/,
  );
  await follow(page, "Report its state", async () => void (await dialog.getByRole("radio", { name: "connected", exact: true }).check()), /^Report state/);
  await expect(page.getByText("1 route from kali to vault")).toBeVisible();
  await page.screenshot({ ...shot("route-by-hand"), fullPage: true });
  // Nothing is left to doubt or to do.
  await expect(page.getByText("Doubt:")).toHaveCount(0);

  await page.getByRole("link", { name: "Hosts" }).click();
  await page.getByRole("button", { name: /kali/ }).first().click();
  await page.getByRole("button", { name: "Edit the route to 10.5.0.0/24" }).click();
  await dialog.getByLabel("Lets through").selectOption("tcp");
  await dialog.getByRole("button", { name: "Save route" }).click();
  await expect(dialog).toBeHidden();
  await expect(page.getByText("tcp only")).toBeVisible();
  await page.screenshot({ ...shot("routing-table"), fullPage: true });
});

test("a change made elsewhere appears on every open page within two seconds", async ({ page, context, lab, request }) => {
  const other = await context.newPage();
  await Promise.all([visit(page, lab, "hosts"), visit(other, lab, "overview")]);
  for (const each of [page, other]) await expect(live(each)).toHaveText("Live");
  await post(request, "/hosts", { operation_id: lab.op, hostname: "appeared-01" });
  await Promise.all([
    expect(page.getByRole("button", { name: /appeared-01/ })).toBeVisible({ timeout: 2000 }),
    expect(other.getByText("Host appeared-01 recorded")).toBeVisible({ timeout: 2000 }),
  ]);
  await other.close();
});

test("a lost tunnel raises one alert on every page, until it is acknowledged, and shows its recovery", async ({ page, lab, request }) => {
  await report(request, lab.tunnels.files, "connected"); // the one the lab starts with
  await visit(page, lab, "hosts");
  await expect(live(page)).toHaveText("Live");
  await expect(page.getByRole("alert")).toHaveCount(0);
  await report(request, lab.tunnels.chisel, "disconnected");
  const strip = page.getByRole("alert");
  await expect(strip).toContainText("operator-01 → pivot-01 is disconnected", { timeout: 2000 });
  await page.screenshot(shot("alert-strip"));
  await report(request, lab.tunnels.chisel, "disconnected");
  for (const name of ["Tunnels", "Route Intelligence", "Dependencies", "Discovery", "Events", "Overview"]) {
    await page.getByRole("link", { name, exact: true }).click();
    await expect(strip).toHaveCount(1);
  }
  await page.reload();
  await expect(strip).toContainText("is disconnected");
  await page.screenshot({ ...shot("overview-attention"), fullPage: true });
  await strip.getByRole("button", { name: "Acknowledge" }).click();
  await expect(strip).toHaveCount(0);
  await page.reload();
  await expect(page.getByRole("button", { name: /^Alerts 1 active, 0 not acknowledged/ })).toBeVisible();
  await expect(strip).toHaveCount(0);

  await report(request, lab.tunnels.chisel, "connected");
  await expect(page.getByRole("button", { name: /^Alerts 0 active/ })).toBeVisible({ timeout: 2000 });
  await page.getByRole("button", { name: /^Alerts/ }).click();
  const drawer = page.getByRole("dialog");
  await expect(drawer.getByText(/pivot-01 is disconnected/)).toHaveCount(1);
  await expect(drawer.getByText(/^Recovered/).first()).toBeVisible();
  await page.screenshot(shot("alerts-drawer"));
  await drawer.getByRole("button", { name: "Close" }).click();

  // Down again is the same alert, for the second time, and new to everyone.
  await report(request, lab.tunnels.chisel, "disconnected");
  await expect(strip).toBeVisible({ timeout: 2000 });
  const alerts = await (await request.get(`${API}/alerts?operation_id=${lab.op}`)).json();
  const same = alerts.filter((a: { subject_id: string; kind: string }) => a.subject_id === lab.tunnels.chisel && a.kind === "tunnel_lost");
  expect(same).toHaveLength(1);
  expect(same[0].occurrences).toBe(2);
});

test("a tool that stops answering leaves its tunnels unknown, never disconnected", async ({ page, lab, request }) => {
  await report(request, lab.tunnels.files, "connected");
  const tool = await post(request, "/integrations", {
    operation_id: lab.op, kind: "ligolo", name: "silent ligolo", host_id: lab.hosts.operator, interval_seconds: 5,
    config: { url: "http://simulated-ligolo:1", username: "ligolo", password_file: "ligolo-password" },
  });
  await visit(page, lab, "tunnels");
  await expect(page.getByRole("alert")).toContainText("silent ligolo does not answer", { timeout: 60_000 });
  await page.screenshot(shot("silent-tool"));
  const tunnels = await (await request.get(`${API}/tunnels?operation_id=${lab.op}`)).json();
  expect(tunnels.filter((t: { state: string }) => t.state === "disconnected")).toEqual([]);
  await request.delete(`${API}/integrations/${tool.id}`);
});

test("changes, and the alerts they cause, normally appear within two seconds", async ({ page, lab, request }) => {
  await report(request, lab.tunnels.files, "connected");
  await visit(page, lab, "tunnels");
  await expect(live(page)).toHaveText("Live");
  const took = { change: [] as number[], alert: [] as number[] };
  // Looked at in every frame. The usual assertions look less and less often, up to a second apart.
  const shows = (text: string) =>
    page.waitForFunction((wanted) => [...document.querySelectorAll("button")].some((b) => b.textContent?.replace(/\s+/g, " ").includes(wanted)), text);
  for (let round = 0; round < 12; round++) {
    const down = round % 2 === 0;
    const start = Date.now();
    await report(request, lab.tunnels.chisel, down ? "disconnected" : "connected");
    await Promise.all([
      shows(`disconnected ${down ? 1 : 0}`).then(() => took.change.push(Date.now() - start)),
      shows(`${down ? 1 : 0} active`).then(() => took.alert.push(Date.now() - start)),
    ]);
  }
  for (const [name, times] of Object.entries(took)) {
    const sorted = times.sort((a, b) => a - b);
    console.log(`${name}: median ${sorted[6]} ms, slowest ${sorted.at(-1)} ms`);
    expect(sorted[6], name).toBeLessThan(2000);
  }
});

test("ordinary scanned targets need no attention", async ({ page, lab, request }) => {
  await report(request, lab.tunnels.files, "connected");
  for (let n = 0; n < 12; n++) await post(request, "/hosts", { operation_id: lab.op, hostname: `scanned-${n}`, primary_role: "target" });
  await visit(page, lab, "overview");
  const section = page.getByRole("region", { name: "Needs attention" });
  await expect(section.getByText(/^Nothing\./)).toBeVisible();
  await expect(section.getByText(/scanned-/)).toHaveCount(0);
  // One the operator called important is a different matter.
  await post(request, "/hosts", { operation_id: lab.op, hostname: "crown-01", primary_role: "target", is_important: true });
  await expect(section.getByText("No route to crown-01 is recorded.")).toBeVisible({ timeout: 2000 });
  await page.screenshot({ ...shot("attention-important"), fullPage: true });
});

test("the engagement decides what may be scanned, whatever the interface says", async ({ page, lab, request, errors }) => {
  await visit(page, lab, "overview");
  await page.getByRole("button", { name: "Edit engagement" }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByLabel("Client").fill("Northwind");
  await dialog.getByLabel("Included ranges").fill("10.10.0.0/24");
  await dialog.getByLabel("Excluded ranges").fill("10.10.0.6");
  await dialog.getByLabel("Rules of engagement").fill("No denial of service.\nCall the client first.");
  await page.screenshot(shot("engagement-form"));
  await dialog.getByRole("button", { name: "Save engagement" }).click();
  await expect(dialog).toBeHidden();
  await expect(page.getByRole("region", { name: "Engagement" }).getByText("10.10.0.6")).toBeVisible();
  await page.screenshot({ ...shot("engagement"), fullPage: true });

  await visit(page, lab, "discovery?tab=scan");
  await page.getByRole("button", { name: "Authorise a range" }).first().click();
  await dialog.getByLabel("Network", { exact: true }).selectOption({ label: "branch A (192.168.1.0/24)" });
  await expect(dialog.getByText(/This would be refused/)).toBeVisible();
  await page.screenshot(shot("scan-refused"));
  await dialog.getByRole("checkbox").check();
  await dialog.getByRole("button", { name: /^Authorise/ }).click();
  await expect(dialog.getByRole("alert")).toContainText("192.168.1.0/24");
  expect(errors.splice(0).every((error) => /409|422/.test(error))).toBe(true);
  const scopes = await (await request.get(`${API}/discovery/scopes?operation_id=${lab.op}`)).json();
  expect(scopes).toEqual([]);
});

test("event search finds what was never loaded into the page", async ({ page, lab, request }) => {
  await post(request, "/hosts", { operation_id: lab.op, hostname: "needle-01" });
  for (let from = 0; from < 220; from += 20)
    await Promise.all(Array.from({ length: 20 }, (_, n) => post(request, "/hosts", { operation_id: lab.op, hostname: `hay-${from + n}` })));
  await visit(page, lab, "events");
  await expect(page.getByText(/latest \d+ shown/)).toBeVisible();
  await expect(page.getByText("Host needle-01 recorded")).toHaveCount(0);
  await page.getByRole("searchbox", { name: "Search all events" }).fill("needle-01");
  await page.keyboard.press("Enter");
  await expect(page.getByText("Host needle-01 recorded")).toBeVisible();
  await expect(page.getByText("1 event matches")).toBeVisible();
  await page.screenshot(shot("event-search"));
  await page.reload(); // the search is in the address
  await expect(page.getByText("1 event matches")).toBeVisible();
  await page.getByRole("button", { name: "Clear" }).click();
  await page.getByRole("button", { name: "Load older events" }).click();
  await expect(page.getByText(/latest 400 shown|latest 2\d\d shown/)).toBeVisible();
});
