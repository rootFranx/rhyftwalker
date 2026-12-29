import type { Page } from "@playwright/test";
import { API, expect, test } from "./lab";
import { token } from "./session";

const LOCAL_API = "http://127.0.0.1:18080/api/v1";

/** A real page of another origin in the operator's signed-in browser. */
async function hostilePage(page: Page, origin: string) {
  await page.route(`${origin}/**`, (route) => route.fulfill({ contentType: "text/html", body: "<title>hostile</title><body></body>" }));
  await page.goto(`${origin}/`);
}

for (const origin of ["http://attacker.example", "http://localhost:9999"]) {
  test(`a page on ${origin} can neither read nor change anything`, async ({ page, request, lab, errors }) => {
    const name = `forged from ${origin}`;
    const answers: number[] = [];
    page.on("response", (response) => response.url().startsWith(LOCAL_API) && answers.push(response.status()));
    await hostilePage(page, origin);
    const read = await page.evaluate(
      async ([api, body, stolen, operation]) => {
        const attempt = (path: string, init?: RequestInit) =>
          fetch(`${api}${path}`, init).then(async (r) => `${r.type}:${await r.text()}`, () => "blocked");
        const element = (tag: "img" | "script" | "iframe", src: string) =>
          new Promise<void>((done) => {
            const node = document.createElement(tag);
            node.onload = node.onerror = () => done();
            node.src = src;
            document.body.append(node);
          });
        const results = [
          await attempt("/operations"),
          await attempt("/operations", { credentials: "include" }),
          await attempt("/operations", { mode: "no-cors" }),
          // Needs no preflight, so only the server can refuse it.
          await attempt("/operations", { method: "POST", mode: "no-cors", body }),
          await attempt("/operations", { method: "POST", headers: { "Content-Type": "application/json" }, body }),
          // Even one that had got hold of a token.
          await attempt("/operations", { method: "POST", headers: { "Content-Type": "application/json", Authorization: `Bearer ${stolen}` }, body }),
          // The live feed is a plain GET, which a page may send anywhere.
          await attempt(`/events/stream?operation_id=${operation}`),
          await attempt(`/events/stream?operation_id=${operation}`, { mode: "no-cors", credentials: "include" }),
          await attempt(`/events/stream?operation_id=${operation}`, { headers: { Authorization: `Bearer ${stolen}` } }),
          await new Promise<string>((done) => {
            const source = new EventSource(`${api}/events/stream?operation_id=${operation}`, { withCredentials: true });
            source.onopen = source.onmessage = () => done("open");
            source.onerror = () => (source.close(), done("blocked"));
          }),
          await attempt("/session", { method: "POST", body: JSON.stringify({ code: "guess" }) }),
        ];
        await element("img", `${api}/operations`);
        await element("script", `${api}/operations`);
        await element("iframe", `${api}/operations`);
        await element("iframe", "http://127.0.0.1:4173/");
        return { results, storage: localStorage.length, frames: [...document.querySelectorAll("iframe")].map((f) => {
          try { return f.contentDocument?.body?.innerText ?? null; } catch { return null; }
        }) };
      },
      [LOCAL_API, JSON.stringify({ name }), token, lab.op] as const,
    );
    expect(read.results).toEqual(Array(11).fill("blocked"));
    expect(read.storage).toBe(0);
    expect(read.frames).toEqual([null, null]);

    // A form is a navigation: the page leaves, but nothing is accepted.
    await page.evaluate(([api, body]) => {
      const form = Object.assign(document.createElement("form"), { method: "POST", action: `${api}/operations`, enctype: "text/plain" });
      form.append(Object.assign(document.createElement("input"), { name: body, value: "" }));
      document.body.append(form);
      form.submit();
    }, [LOCAL_API, JSON.stringify({ name })] as const);
    await page.waitForURL(`${LOCAL_API}/operations`);
    await expect(page.locator("body")).not.toContainText('"id"');

    // Of the answers the browser shows at all, each is a refusal, and nothing was recorded.
    expect(answers.length).toBeGreaterThan(0);
    expect(new Set(answers)).toEqual(new Set([403]));
    const names = (await (await request.get(`${API}/operations`)).json()).map((o: { name: string }) => o.name);
    expect(names).not.toContain(name);
    errors.length = 0; // each refusal
  });
}

test("a name pointed at this machine reaches neither the interface nor the API", async ({ page, errors }) => {
  for (const url of ["http://rebind.example:18080/api/v1/operations", "http://rebind.example:18080/api/v1/health", "http://rebind.example:4173/"]) {
    const response = await page.goto(url);
    expect(response!.status(), url).toBe(421);
  }
  // Same origin as the API by now, so no browser rule stands in the way.
  await page.route("http://rebind.example:18080/", (route) => route.fulfill({ contentType: "text/html", body: "<title>hostile</title>" }));
  await page.goto("http://rebind.example:18080/");
  const status = await page.evaluate(
    (stolen) => fetch("/api/v1/operations", { headers: { Authorization: `Bearer ${stolen}` } }).then((r) => r.status),
    token,
  );
  expect(status).toBe(421);
  errors.length = 0;
});
