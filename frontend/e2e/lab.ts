import { expect, test as base, type APIRequestContext, type Page } from "@playwright/test";
import { token } from "./session";

export const API = process.env.E2E_API_URL ?? "http://localhost:18080/api/v1";

async function send<T = { id: string }>(api: APIRequestContext, method: "post" | "patch", path: string, data: object): Promise<T> {
  const response = await api[method](`${API}${path}`, { data });
  expect(response.ok(), `${method} ${path}: ${await response.text()}`).toBe(true);
  return (await response.json()) as T;
}

/**
 * Two pivots, two branches that use the same range, three parallel tunnels,
 * and a domain controller reachable only through db-01.
 */
async function createLab(api: APIRequestContext) {
  const post = (path: string, data: object) => send(api, "post", path, data).then((r) => r.id);
  const op = await post("/operations", { name: "Northwind assessment" });
  const host = (hostname: string | null, primary_role: string) =>
    post("/hosts", { operation_id: op, hostname, primary_role });
  const hosts = {
    operator: await host("operator-01", "operator"),
    pivot1: await host("pivot-01", "pivot"),
    pivot2: await host("pivot-02", "pivot"),
    db: await host("db-01", "target"),
    dc: await host("dc-01", "target"),
    files: await host("files-01", "target"),
    unnamed: await host(null, "unknown"),
  };
  const network = (cidr: string, label: string, is_target_scope = false) =>
    post("/networks", { operation_id: op, cidr, label, is_target_scope });
  const networks = {
    dmz: await network("10.10.0.0/24", "dmz"),
    branchA: await network("192.168.1.0/24", "branch A", true),
    branchB: await network("192.168.1.0/24", "branch B", true),
  };
  const attach = (host_id: string, network_id: string, ip_address: string, interface_name: string) =>
    post("/network-interfaces", { host_id, network_id, ip_address, interface_name });
  await attach(hosts.pivot1, networks.dmz, "10.10.0.5", "eth0");
  await attach(hosts.pivot2, networks.dmz, "10.10.0.6", "eth0");
  await attach(hosts.pivot1, networks.branchA, "192.168.1.2", "eth1");
  await attach(hosts.files, networks.branchA, "192.168.1.20", "ens18");
  await attach(hosts.pivot2, networks.branchB, "192.168.1.2", "eth1");
  await attach(hosts.db, networks.branchB, "192.168.1.20", "ens18");
  await attach(hosts.unnamed, networks.branchB, "192.168.1.77", "en0");

  const tunnel = async (
    source_host_id: string,
    target_host_id: string | null,
    technology: string,
    tunnel_type: string,
    state: string | null,
    listener_port?: number,
    forwards_to?: string,
  ) => {
    const id = await post("/tunnels", {
      operation_id: op,
      source_host_id,
      target_host_id,
      technology,
      tunnel_type,
      listener_port,
      listener_protocol: listener_port ? "tcp" : undefined,
      forwards_to,
      evidence_source: "operator notes",
    });
    if (state) await send(api, "patch", `/tunnels/${id}/state`, { state, reporter: "lead" });
    return id;
  };
  const tunnels = {
    chisel: await tunnel(hosts.operator, hosts.pivot1, "chisel", "socks", "connected", 1080),
    ligolo: await tunnel(hosts.operator, hosts.pivot1, "ligolo", "other", null),
    reverse: await tunnel(hosts.pivot1, hosts.operator, "manual", "reverse_tunnel", "reachable", 2222),
    second: await tunnel(hosts.operator, hosts.pivot2, "chisel", "socks", "reachable", 1081),
    pivot1Db: await tunnel(hosts.pivot1, hosts.db, "manual", "socks", "connected", 1090),
    pivot2Db: await tunnel(hosts.pivot2, hosts.db, "manual", "socks", null, 1090),
    dbDc: await tunnel(hosts.db, hosts.dc, "manual", "socks", "connected", 1091),
    files: await tunnel(hosts.pivot1, hosts.files, "manual", "port_forward", "disconnected", 445, "127.0.0.1:445"),
    listener: await tunnel(hosts.pivot2, null, "manual", "reverse_tunnel", "connected", 4444),
  };
  // An hour-old report arriving late: logged, not applied.
  await send(api, "patch", `/tunnels/${tunnels.chisel}/state`, {
    state: "disconnected",
    reporter: "late notes",
    occurred_at: new Date(Date.now() - 3_600_000).toISOString(),
  });
  const depend = (dependent_tunnel_id: string, depends_on_tunnel_id: string, dependency_type = "routing") =>
    post("/dependencies", { dependent_tunnel_id, depends_on_tunnel_id, dependency_type });
  await depend(tunnels.pivot1Db, tunnels.chisel);
  await depend(tunnels.files, tunnels.chisel);
  await depend(tunnels.dbDc, tunnels.pivot1Db);
  await depend(tunnels.listener, tunnels.second, "host_availability");
  return { op, hosts, networks, tunnels };
}

export type Lab = Awaited<ReturnType<typeof createLab>>;

export const test = base.extend<{ lab: Lab; errors: string[] }>({
  request: async ({ playwright }, provide) => {
    const api = await playwright.request.newContext({ extraHTTPHeaders: { Authorization: `Bearer ${token}` } });
    await provide(api);
    await api.dispose();
  },
  lab: async ({ request }, provide) => provide(await createLab(request)),
  // Any uncaught error or console error fails the test that caused it.
  errors: [
    async ({ page }, provide) => {
      const errors: string[] = [];
      page.on("pageerror", (error) => errors.push(String(error)));
      page.on("console", (message) => message.type() === "error" && errors.push(message.text()));
      await provide(errors);
      expect(errors).toEqual([]);
    },
    { auto: true },
  ],
});

export const visit = (page: Page, lab: Lab, path: string) => page.goto(`/operations/${lab.op}/${path}`);

/** Opens a canvas workspace and waits for its layout to come to rest. */
export async function visitCanvas(page: Page, lab: Lab, path: string) {
  await page.addInitScript(() => {
    window.__RHYFT_E2E__ = {};
  });
  await visit(page, lab, path);
  await page.waitForFunction(() => window.__RHYFT_E2E__?.settled, undefined, { timeout: 45_000 });
}

/** Clicks the pixels where an element is drawn, exactly as a person would. */
export async function clickOnCanvas(page: Page, elementId: string) {
  const locate = () => page.evaluate((id) => window.__RHYFT_E2E__?.screenPosition?.(id) ?? null, elementId);
  let point = await locate();
  // The view shifts when the side panel opens or closes; wait until it is still.
  await expect(async () => {
    const last = point;
    await page.waitForTimeout(250);
    point = await locate();
    expect(point, `${elementId} is drawn`).not.toBeNull();
    expect(point).toEqual(last);
  }).toPass();
  await page.mouse.move(point!.x, point!.y, { steps: 4 });
  await page.waitForTimeout(300);
  await page.mouse.click(point!.x, point!.y);
}

export { expect };
