import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import App from "./App";
import { getSession, setSession } from "./api/session";
import { REPORT_EVERY_MS } from "./features/access/activity";
import { describeEvent, namesInLog } from "./features/events/describe";
import { event, host, tunnel } from "./test/lab";
import { API, lab, server, writes } from "./test/server";

const open = (path = "/") =>
  render(
    <MemoryRouter initialEntries={[path]}>
      <App />
    </MemoryRouter>,
  );
const button = (name: string | RegExp) => screen.findByRole("button", { name });

describe("signing in", () => {
  afterEach(() => window.history.replaceState(null, "", "/"));

  it("shows and asks for nothing without a session", async () => {
    setSession(null);
    const asked: string[] = [];
    server.events.on("request:start", ({ request }) => void asked.push(request.url));
    open("/operations/op-1/hosts");
    expect(await screen.findByText(/rhyftwalker link/)).toBeVisible();
    expect(asked).toEqual([]);
    server.events.removeAllListeners();
  });

  it("uses the code in the link once and takes it out of the address", async () => {
    setSession(null);
    window.history.replaceState(null, "", "/#sign-in=good-code");
    open();
    expect(await screen.findByRole("heading", { name: "Operations" })).toBeVisible();
    expect(window.location.hash).toBe("");
    expect(getSession()).toBe("new-session");
    expect(writes).toEqual([{ method: "POST", path: "/session", body: { code: "good-code" } }]);
  });

  it("says why a link was refused, and takes a pasted one", async () => {
    setSession(null);
    window.history.replaceState(null, "", "/#sign-in=used-code");
    open();
    expect(await screen.findByText(/already used/)).toBeVisible();
    await userEvent.type(screen.getByLabelText("Or paste the link here"), "http://127.0.0.1:4173/#sign-in=good-code");
    await userEvent.click(await button("Sign in"));
    expect(await screen.findByRole("heading", { name: "Operations" })).toBeVisible();
  });

  it.each([
    ["used or expired", "used-code"],
    ["cut short", ""],
    ["malformed", "%00<script>"],
  ])("keeps a session when a link that is %s is opened", async (_, code) => {
    window.history.replaceState(null, "", `/#sign-in=${code}`);
    open();
    expect(await screen.findByRole("heading", { name: "Operations" })).toBeVisible();
    await waitFor(() => expect(window.location.hash).toBe(""));
    await new Promise((done) => setTimeout(done, 100));
    expect(getSession()).toBe("test-session");
    expect(screen.getByRole("heading", { name: "Operations" })).toBeVisible();
  });

  it("does not show the current session to a link's server, and keeps it when that cannot be reached", async () => {
    let sent: string | null = "nothing yet";
    server.use(
      http.post(`${API}/session`, ({ request }) => {
        sent = request.headers.get("Authorization");
        return HttpResponse.error();
      }),
    );
    window.history.replaceState(null, "", "/#sign-in=good-code");
    open();
    await waitFor(() => expect(sent).toBeNull());
    await new Promise((done) => setTimeout(done, 100));
    expect(getSession()).toBe("test-session");
  });

  it("takes a link pasted into a tab that is already open", async () => {
    setSession(null);
    open();
    await screen.findByText(/rhyftwalker link/);
    window.location.hash = "#sign-in=good-code";
    expect(await screen.findByRole("heading", { name: "Operations" })).toBeVisible();
    expect(getSession()).toBe("new-session");
    expect(window.location.hash).toBe("");
  });

  it("reports use, at most once a minute, and nothing when only the page is active", async () => {
    let reports = 0;
    server.use(http.post(`${API}/session/activity`, () => (reports++, new HttpResponse(null, { status: 204 }))));
    open();
    await screen.findByRole("heading", { name: "Operations" });
    fireEvent.pointerMove(document.body);
    window.dispatchEvent(new Event("focus"));
    document.dispatchEvent(new Event("visibilitychange"));
    await new Promise((done) => setTimeout(done, 100));
    expect(reports).toBe(0);
    fireEvent.keyDown(document.body, { key: "a" });
    fireEvent.pointerDown(document.body);
    await waitFor(() => expect(reports).toBe(1));
    const later = Date.now() + REPORT_EVERY_MS;
    vi.spyOn(Date, "now").mockReturnValue(later);
    fireEvent.wheel(document.body);
    await waitFor(() => expect(reports).toBe(2));
  });

  it("sends the session with each request and returns here when it ends", async () => {
    let sent: string | null = null;
    server.use(
      http.get(`${API}/operations`, ({ request }) => {
        sent = request.headers.get("Authorization");
        return HttpResponse.json({ detail: "Sign in first." }, { status: 401 });
      }),
    );
    open();
    expect(await screen.findByText(/rhyftwalker link/)).toBeVisible();
    expect(sent).toBe("Bearer test-session");
    expect(getSession()).toBeNull();
  });

  it("signs out even when the server cannot be reached", async () => {
    server.use(http.delete(`${API}/session`, () => HttpResponse.error()));
    open();
    await userEvent.click(await button("Sign out"));
    expect(await screen.findByText(/rhyftwalker link/)).toBeVisible();
    expect(getSession()).toBeNull();
  });
});

describe("operations", () => {
  it("renames and archives", async () => {
    open();
    await userEvent.click(await button("Rename Lab"));
    const name = screen.getByLabelText("New name");
    await userEvent.clear(name);
    await userEvent.type(name, "Better");
    await userEvent.click(await button("Rename"));
    await userEvent.click(await button("Archive Better"));
    expect(await screen.findByRole("heading", { name: "Archived" })).toBeVisible();
    expect(writes.map((w) => w.body)).toEqual([{ name: "Better" }, { status: "archived" }]);
  });

  it("deletes only an archived operation, once its name is typed", async () => {
    open();
    await button("Archive Lab");
    expect(screen.queryByRole("button", { name: /^Delete/ })).not.toBeInTheDocument();
    await userEvent.click(await button("Archive Lab"));
    await userEvent.click(await button("Delete Lab"));
    const dialog = await screen.findByRole("dialog");
    expect(await within(dialog).findByText(/3 hosts, 2 networks and 1 interface will be removed/)).toBeVisible();
    const confirm = within(dialog).getByRole("button", { name: "Delete operation" });
    expect(confirm).toBeDisabled();
    await userEvent.type(within(dialog).getByLabelText("Type Lab to confirm"), "lab");
    expect(confirm).toBeDisabled();
    await userEvent.clear(within(dialog).getByLabelText("Type Lab to confirm"));
    await userEvent.type(within(dialog).getByLabelText("Type Lab to confirm"), "Lab");
    await userEvent.click(within(dialog).getByRole("checkbox"));
    await userEvent.click(within(dialog).getByRole("button", { name: "Delete operation and history" }));
    await waitFor(() => expect(writes.at(-1)?.body).toEqual({ confirm_name: "Lab", erase_history: true }));
  });

  it("keeps the history of a deleted operation readable", async () => {
    lab.deleted = [
      { operation_id: "gone", name: "Old", deleted_at: "2026-01-10T09:00:00Z", deleted_by: "operator", history_kept: true, removed: { hosts: 1 } },
      { operation_id: "erased", name: null, deleted_at: "2026-01-10T09:00:00Z", deleted_by: "operator", history_kept: false, removed: {} },
    ];
    open();
    expect(await screen.findByText("Name and history erased")).toBeVisible();
    await userEvent.click(await button("Show history"));
    expect(await screen.findByText(/pivot (recorded|added)|Host pivot/)).toBeVisible();
  });

  it("offers no changes in an archived operation", async () => {
    lab.operation.status = "archived";
    open("/operations/op-1/hosts?sel=host:pivot");
    expect(await screen.findByText("Archived, read-only")).toBeVisible();
    await userEvent.click(await button("Add interface"));
    expect(await screen.findByText(/nothing in it can be changed/)).toBeVisible();
    expect(screen.queryByRole("button", { name: "Record interface" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Record" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Remove" })).not.toBeInTheDocument();
  });
});

describe("removing and correcting records", () => {
  it("says what goes with a host, then removes it", async () => {
    lab.hosts.push(host("typo"));
    open("/operations/op-1/hosts");
    await userEvent.click(await button(/^typo/));
    await userEvent.click(await button("Remove"));
    const dialog = await screen.findByRole("dialog");
    expect(await within(dialog).findByText("interface 10.0.0.9")).toBeVisible();
    await userEvent.click(within(dialog).getByRole("button", { name: "Remove host" }));
    await waitFor(() => expect(writes).toEqual([{ method: "DELETE", path: "/records/host/typo", body: null }]));
    await waitFor(() => expect(screen.queryByRole("button", { name: /^typo/ })).not.toBeInTheDocument());
  });

  it("explains what stands in the way", async () => {
    open("/operations/op-1/hosts");
    await userEvent.click(await button(/^db/));
    await userEvent.click(await button("Remove"));
    const dialog = await screen.findByRole("dialog");
    expect(await within(dialog).findByText(/1 tunnel starts or ends here/)).toBeVisible();
    expect(within(dialog).getByRole("button", { name: "Remove host" })).toBeDisabled();
  });

  it("does not offer to remove what a source reported", async () => {
    lab.hosts[1]!.last_observed_at = "2026-01-10T09:00:00Z";
    open("/operations/op-1/hosts");
    await userEvent.click(await button(/^pivot/));
    expect(await screen.findByRole("heading", { name: "pivot" })).toBeVisible();
    expect(screen.queryByRole("button", { name: "Remove" })).not.toBeInTheDocument();
  });

  it("corrects and removes a dependency", async () => {
    open("/operations/op-1/dependencies?sel=tunnel:t3");
    await userEvent.click(await button(/^Correct dependency/));
    await userEvent.selectOptions(await screen.findByLabelText("Because of"), "process");
    await userEvent.click(await button("Save changes"));
    await waitFor(() => expect(writes[0]).toMatchObject({ method: "PATCH", path: "/dependencies/d1" }));
    await userEvent.click(await button(/^Remove dependency on/));
    await userEvent.click(await button("Remove dependency"));
    await waitFor(() => expect(writes[1]).toEqual({ method: "DELETE", path: "/dependencies/d1", body: null }));
  });
});

it("names what is gone from the copies in the log, without linking to it", () => {
  const none = { hostById: new Map(), networkById: new Map(), tunnelById: new Map() };
  const added = (id: number, record: object) => event(id, "host_added", { host_id: (record as { id: string }).id, record });
  const log = [
    event(4, "tunnel_state_reported", { tunnel_id: "gone", reported_state: "connected", reporter: "lead", applied: true }),
    event(3, "tunnel_declared", { tunnel_id: "gone", technology: "chisel", record: tunnel("gone", "h1", "h2") }),
    added(2, host("h2", "target", "vault")),
    added(1, host("h1", "pivot", "jump")),
  ];
  const { summary, subject } = describeEvent(log[0]!, none, namesInLog(log));
  expect(summary).toBe("jump → vault reported connected by lead");
  expect(subject).toBeNull();
});

it("describes every change made by hand without showing its raw name", () => {
  const names = { hostById: new Map(), networkById: new Map(), tunnelById: new Map() };
  const say = (type: string, payload: Record<string, unknown>) => describeEvent(event(1, type, payload), names).summary;
  expect(say("operation_renamed", { name: "B", previous: { name: "A" } })).toBe("Operation renamed from “A” to “B”");
  expect(say("record_removed", { entity_type: "host", name: "typo", also_removed: [{}, {}] })).toMatch(/typo removed, with 2 parts of it/);
  for (const type of ["operation_archived", "operation_restored", "operation_deleted", "dependency_updated", "dependency_removed"]) {
    expect(say(type, { name: "x" })).not.toContain("_");
  }
});
