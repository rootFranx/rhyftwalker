import { readFileSync } from "node:fs";
import type { Page } from "@playwright/test";
import { API, expect, test, visit } from "./lab";

const shot = (name: string) => ({ path: `test-results/shots/${name}.png` });

async function saved(page: Page, button: string) {
  const waiting = page.waitForEvent("download");
  await page.getByRole("button", { name: button }).click();
  const file = await waiting;
  return { name: file.suggestedFilename(), text: readFileSync((await file.path())!, "utf8") };
}

test("a note is written on a host, read beside its route, and ends up in the report", async ({ page, lab }) => {
  await visit(page, lab, `hosts?sel=host:${lab.hosts.pivot1}`);
  await page.getByRole("button", { name: "Add note" }).click();
  await page.getByRole("textbox", { name: "New note" }).fill("Reboots every night at 03:00.");
  await page.getByRole("button", { name: "Save note" }).click();
  // Only a saved note can be edited. Until then its text is still in the form.
  await expect(page.getByRole("button", { name: "Edit note" })).toBeVisible();
  await expect(page.getByRole("region", { name: "Notes" }).getByRole("paragraph")).toHaveText("Reboots every night at 03:00.");
  await page.screenshot(shot("host-notes"));

  await visit(page, lab, "report");
  const report = await saved(page, "Download report");
  expect(report.name).toMatch(/^northwind-assessment-report-\d{8}-\d{4}\.html$/);
  expect(report.text).toContain("Reboots every night at 03:00.");
  await page.getByRole("checkbox", { name: /Operator notes/ }).check();
  expect((await saved(page, "Download report")).text).not.toContain("Reboots every night");
});

test("the report opens by itself, runs nothing and asks for nothing", async ({ page, lab, context }) => {
  await visit(page, lab, "report");
  await page.screenshot(shot("report-page"));
  const popup = context.waitForEvent("page");
  await page.getByRole("button", { name: "Read it now" }).click();
  const report = await popup;
  const asked: string[] = [];
  report.on("request", (request) => asked.push(request.url()));
  await expect(report.getByRole("heading", { name: "Northwind assessment" })).toBeVisible();
  await expect(report.locator("svg.drawing")).toBeVisible();
  for (const name of ["Executive summary", "Network topology", "Important routes and their evidence", "Freshness and limits of verification"]) {
    await expect(report.getByRole("heading", { name })).toBeVisible();
  }
  // The style the page carries is applied: its own policy allows it.
  expect(await report.locator("main").evaluate((element) => getComputedStyle(element).maxWidth)).toBe("1120px");
  expect(asked.filter((url) => !url.startsWith("blob:"))).toEqual([]);
  expect(await report.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
});

test("JSON and CSV leave the browser with the same ids", async ({ page, lab, request }) => {
  await visit(page, lab, "report");
  const json = JSON.parse((await saved(page, "Download JSON")).text);
  expect(json.counts.hosts).toBe((await (await request.get(`${API}/hosts?operation_id=${lab.op}`)).json()).length);
  const csv = await saved(page, "Download tunnels as CSV");
  expect(csv.name).toMatch(/tunnels-.*\.csv$/);
  for (const { id } of json.tunnels) expect(csv.text).toContain(id);
  await page.getByRole("checkbox", { name: /Event history/ }).check();
  await expect(page.getByRole("button", { name: "Download events as CSV" })).toHaveCount(0);
  expect(JSON.parse((await saved(page, "Download JSON")).text).events).toBeUndefined();
});
