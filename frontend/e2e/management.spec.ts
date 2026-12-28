import { API, expect, test, visit } from "./lab";

const shot = (name: string) => ({ path: `test-results/shots/${name}.png` });

test("an operation is renamed, archived, restored and finally deleted with its history kept", async ({ page, lab, request }) => {
  const name = `Harbour ${lab.op.slice(0, 8)}`;
  await request.patch(`${API}/operations/${lab.op}`, { data: { name: `${name} old` } });
  await page.goto("/");
  await page.getByRole("button", { name: `Rename ${name} old` }).click();
  await page.getByLabel("New name").fill(name);
  await page.getByRole("button", { name: "Rename", exact: true }).click();
  await page.getByRole("button", { name: `Archive ${name}` }).click();
  await expect(page.getByRole("button", { name: `Restore ${name}` })).toBeVisible();
  await page.screenshot({ ...shot("operations-archived"), fullPage: true });

  await visit(page, lab, "hosts");
  await expect(page.getByText("Archived, read-only")).toBeVisible();
  await page.getByRole("button", { name: /db-01/ }).first().click();
  await expect(page.getByRole("heading", { name: "db-01" })).toBeVisible();
  await expect(page.getByRole("button", { name: "Remove", exact: true })).toHaveCount(0);
  await page.screenshot(shot("archived-hosts"));
  const refused = await request.post(`${API}/hosts`, { data: { operation_id: lab.op, hostname: "late" } });
  expect(refused.status()).toBe(409);

  await page.goto("/");
  await page.getByRole("button", { name: `Restore ${name}` }).click();
  await page.getByRole("button", { name: `Archive ${name}` }).click();
  await page.getByRole("button", { name: `Delete ${name}` }).click();
  const dialog = page.getByRole("dialog");
  await expect(dialog.getByText(/7 hosts, 3 networks, 7 interfaces, 9 tunnels and 4 dependencies/)).toBeVisible();
  await expect(dialog.getByRole("button", { name: "Delete operation" })).toBeDisabled();
  await page.screenshot(shot("delete-operation"));
  await dialog.getByLabel(`Type ${name} to confirm`).fill(name);
  await dialog.getByRole("button", { name: "Delete operation" }).click();
  await expect(dialog).toBeHidden();

  const item = page.getByRole("listitem").filter({ hasText: name }).first();
  await item.getByRole("button", { name: "Show history" }).click();
  await expect(item.getByText(`Operation renamed from “${name} old” to “${name}”`)).toBeVisible();
  await expect(item.getByText("pivot-01 → db-01 reported connected by lead")).toBeVisible();
  await page.screenshot({ ...shot("deleted-history"), fullPage: true });
  expect((await request.get(`${API}/operations/${lab.op}`)).status()).toBe(404);
});

test("a record entered by mistake is removed, and one in use is explained", async ({ page, lab }) => {
  await visit(page, lab, "hosts");
  await page.getByRole("button", { name: /db-01/ }).first().click();
  await page.getByRole("button", { name: "Remove", exact: true }).click();
  const dialog = page.getByRole("dialog");
  await expect(dialog.getByText("3 tunnels start or end here", { exact: false })).toBeVisible();
  await expect(dialog.getByRole("button", { name: "Remove host" })).toBeDisabled();
  await page.screenshot(shot("remove-blocked"));
  await dialog.getByRole("button", { name: "Cancel" }).click();

  await page.getByRole("button", { name: /192\.168\.1\.77/ }).first().click();
  await page.getByRole("button", { name: "Remove", exact: true }).click();
  await expect(dialog.getByText("interface 192.168.1.77")).toBeVisible();
  await page.screenshot(shot("remove-host"));
  await dialog.getByRole("button", { name: "Remove host" }).click();
  await expect(dialog).toBeHidden();
  await expect(page.getByText("192.168.1.77")).toHaveCount(0);
  await visit(page, lab, "events");
  await expect(page.getByText(/removed, with 1 part of it/).first()).toBeVisible();
  await page.screenshot(shot("events-removed"));
});

test("a dependency is corrected and removed", async ({ page, lab }) => {
  await visit(page, lab, `dependencies?sel=tunnel:${lab.tunnels.dbDc}`);
  await page.getByRole("button", { name: /^Correct dependency on/ }).click();
  await page.getByLabel("Because of").selectOption("process");
  await page.getByRole("button", { name: "Save changes" }).click();
  await expect(page.getByText("for process")).toBeVisible();
  await page.screenshot(shot("dependency-actions"));
  await page.getByRole("button", { name: /^Remove dependency on/ }).click();
  await page.getByRole("dialog").getByRole("button", { name: "Remove dependency" }).click();
  await expect(page.getByRole("button", { name: /^Correct dependency on/ })).toHaveCount(0);
});
