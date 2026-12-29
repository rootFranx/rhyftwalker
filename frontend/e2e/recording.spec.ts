import { expect, test } from "./lab";

test("an operation can be built from nothing in the interface", async ({ page, errors }) => {
  await page.goto("/");
  await page.getByLabel("Name").fill("Built by hand");
  await page.screenshot({ path: "test-results/shots/operations.png" });
  await page.getByRole("button", { name: "Create operation" }).click();
  await expect(page.getByText("This operation has no hosts yet")).toBeVisible();

  const dialog = page.getByRole("dialog");
  const record = async (kind: string, fill: () => Promise<void>) => {
    await page.locator("summary", { hasText: "Record" }).click();
    await page.getByRole("button", { name: kind, exact: true }).click();
    await fill();
    await dialog.getByRole("button", { name: /^Record/ }).click();
    await expect(dialog).toBeHidden();
  };
  for (const [name, role] of [["kali", "operator"], ["jump", "pivot"], ["vault", "target"]]) {
    await record("Host", async () => {
      await dialog.getByLabel("Hostname").fill(name);
      await dialog.getByLabel("Role", { exact: true }).selectOption(role);
    });
  }
  await record("Network", async () => {
    await dialog.getByLabel("CIDR").fill("172.16.5.0/24");
    await dialog.getByLabel("Label").fill("server vlan");
  });

  // A wrong address is refused with the reason, then corrected in place.
  await page.locator("summary", { hasText: "Record" }).click();
  await page.getByRole("button", { name: "Interface", exact: true }).click();
  await dialog.getByLabel("Host", { exact: true }).selectOption({ label: "vault" });
  await dialog.getByLabel("IP address").fill("172.16.9.9");
  await dialog.getByLabel("Network").selectOption({ label: "server vlan (172.16.5.0/24)" });
  await dialog.getByRole("button", { name: "Record interface" }).click();
  await expect(dialog.getByRole("alert")).toContainText("172.16.9.9 is not inside 172.16.5.0/24");
  expect(errors.splice(0)).toEqual([expect.stringContaining("422")]); // the refusal itself
  await page.screenshot({ path: "test-results/shots/form-error.png" });
  await dialog.getByLabel("IP address").fill("172.16.5.9");
  await dialog.getByRole("button", { name: "Record interface" }).click();
  await expect(dialog).toBeHidden();

  for (const [source, target] of [["kali", "jump"], ["jump", "vault"]]) {
    await record("Tunnel", async () => {
      await dialog.getByLabel("Source host").selectOption({ label: source });
      await dialog.getByLabel("Target host").selectOption({ label: target });
    });
  }
  await record("Dependency", async () => {
    await dialog.getByLabel("This tunnel").selectOption({ index: 2 });
    await dialog.getByLabel("Stops working if this one fails").selectOption({ index: 1 });
  });

  await page.getByRole("link", { name: "Tunnels", exact: true }).click();
  await page.getByRole("button", { name: /show details/ }).first().click();
  await page.getByRole("button", { name: "Report state" }).click();
  await dialog.getByRole("radio", { name: "connected", exact: true }).check();
  await dialog.getByRole("button", { name: "Report state" }).click();
  await expect(dialog).toBeHidden();
  await expect(page.getByRole("button", { name: /connected: hide details/ })).toBeVisible();

  await page.getByRole("link", { name: "Overview" }).click();
  await expect(page.getByText("3 hosts, 1 network, 2 tunnels and 1 dependency recorded")).toBeVisible();
  // Nobody reported on the second tunnel, so the host behind it is not counted as reached.
  await expect(page.getByText("1 of 2 other hosts")).toBeVisible();
  await expect(page.getByText("Uncertain: 1")).toBeVisible();
});
