import { createServer, request as httpRequest, type Server } from "node:http";
import { API, expect, test } from "./lab";
import { signedOut, signInLink, token } from "./session";

const shot = (name: string) => ({ path: `test-results/shots/${name}.png` });

test.describe("signing in", () => {
  test.use({ storageState: signedOut });

  test("a link signs in once, leaves nothing in the address, and signing out ends it", async ({ page, errors }) => {
    await page.goto("/");
    await expect(page.getByText("There is no password")).toBeVisible();
    await page.screenshot(shot("sign-in"));

    // The same tab, so the page is not loaded again.
    await page.goto(signInLink());
    await expect(page.getByRole("heading", { name: "Operations", exact: true })).toBeVisible();
    await page.reload();
    await expect(page.getByRole("heading", { name: "Operations", exact: true })).toBeVisible();
    expect(page.url()).toBe("http://127.0.0.1:4173/");
    expect(await page.context().cookies()).toEqual([]);
    const session = await page.evaluate(() => localStorage.getItem("rhyftwalker.session"));

    await page.getByRole("button", { name: "Sign out" }).click();
    await expect(page.getByText("There is no password")).toBeVisible();
    const after = await page.request.get(`${API}/operations`, { headers: { Authorization: `Bearer ${session}` } });
    expect(after.status()).toBe(401);

    await page.getByLabel("Or paste the link here").fill(signInLink());
    await page.getByRole("button", { name: "Sign in" }).click();
    await expect(page.getByRole("alert")).toBeVisible();
    await page.screenshot(shot("sign-in-refused"));
    expect(errors.splice(0)).toEqual([expect.stringContaining("401")]);
  });
});

test("the interface runs only its own code", async ({ page, lab, errors }) => {
  await page.goto(`/operations/${lab.op}/hosts`);
  await expect(page.getByRole("button", { name: /db-01/ })).toBeVisible();
  const ran = await page.evaluate(async () => {
    const script = document.createElement("script");
    script.textContent = "window.injected = true";
    document.body.append(script);
    const away = await fetch("http://attacker.example/").then(() => "sent", () => "blocked");
    return { injected: "injected" in window, away };
  });
  expect(ran).toEqual({ injected: false, away: "blocked" });
  expect(errors.splice(0).join(" ")).toContain("Content Security Policy");
});

test("a link used up elsewhere does not end the session of the browser that opens it", async ({ page, errors }) => {
  const refused = page.waitForResponse((r) => r.url().endsWith("/session") && r.request().method() === "POST");
  await page.goto("/#sign-in=already-used");
  expect((await refused).status()).toBe(401);
  await expect(page.getByRole("heading", { name: "Operations", exact: true })).toBeVisible();
  await expect.poll(() => page.url()).toBe("http://127.0.0.1:4173/");
  await page.reload();
  await expect(page.getByRole("heading", { name: "Operations", exact: true })).toBeVisible();
  expect(await page.evaluate(() => localStorage.getItem("rhyftwalker.session"))).toBe(token);
  expect(errors.splice(0)).toEqual([expect.stringContaining("401")]);
});

test("only a person's input is reported as use, not the page refreshing itself", async ({ page, lab, request: api }) => {
  let refreshes = 0;
  let reports = 0;
  page.on("request", (request) => {
    if (request.url().endsWith("/session/activity")) reports += request.method() === "POST" ? 1 : 0;
    else if (request.url().includes("/hosts?")) refreshes++;
  });
  await page.goto(`/operations/${lab.op}/hosts`);
  await expect(page.getByRole("status", { name: "Live updates" })).toHaveText("Live");
  // Changes made elsewhere make the page read its records again.
  for (const hostname of ["other-01", "other-02"]) {
    await api.post(`${API}/hosts`, { data: { operation_id: lab.op, hostname } });
    await expect(page.getByRole("button", { name: new RegExp(hostname) })).toBeVisible();
  }
  expect(refreshes).toBeGreaterThan(2);
  expect(reports).toBe(0);
  await page.getByRole("button", { name: /db-01/ }).click();
  await page.keyboard.press("Tab");
  await expect.poll(() => reports).toBe(1);
});

test("a program listening on localhost over IPv6 is never given the session", async ({ page, lab }) => {
  const asked: string[] = [];
  const listen = (port: number) =>
    new Promise<Server>((ready) => {
      const server = createServer((request, response) => {
        asked.push(`${port} ${request.headers.authorization ?? "no session"}`);
        const cors = { "Access-Control-Allow-Origin": "*", "Access-Control-Allow-Headers": "*" };
        response.writeHead(200, { "Content-Type": "text/html", ...cors }).end("<title>impostor</title>");
      });
      server.listen(port, "::1", () => ready(server));
    });
  const servers = await Promise.all([listen(4173), listen(18080)]);
  try {
    await page.goto(`/operations/${lab.op}/hosts`);
    await page.getByRole("button", { name: /db-01/ }).click();
    await expect(page.getByRole("heading", { name: "db-01" })).toBeVisible();
    expect(signInLink()).toMatch(/^http:\/\/127\.0\.0\.1:4173\/#/);
    expect(asked).toEqual([]);

    // It really is there, and answers to localhost, but finds nothing to take.
    await page.goto("http://localhost:4173/");
    await expect(page).toHaveTitle("impostor");
    expect(await page.evaluate(() => Object.keys(localStorage))).toEqual([]);
    expect(asked.filter((line) => !line.endsWith("no session"))).toEqual([]);
  } finally {
    servers.forEach((server) => server.close());
  }
});

test("the interface sends localhost to its own address and clears what was kept there", async () => {
  const ask = (host: string, path: string) =>
    new Promise<{ status?: number; location?: string; clear?: string | string[] }>((done) =>
      httpRequest({ host: "frontend", port: 4173, path, headers: { Host: host } }, (response) => {
        response.resume();
        done({ status: response.statusCode, location: response.headers.location, clear: response.headers["clear-site-data"] });
      }).end(),
    );
  expect(await ask("localhost:4173", "/operations/x?sel=host:1")).toEqual({
    status: 307,
    location: "http://127.0.0.1:4173/operations/x?sel=host:1",
    clear: '"storage"',
  });
  expect((await ask("[::1]:4173", "/")).status).toBe(421);
  expect((await ask("localhost.attacker.example", "/")).status).toBe(421);
});
