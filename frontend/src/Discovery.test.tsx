import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it } from "vitest";
import App from "./App";
import { alert, attention, host, iface, integration, job, observation, route, scope } from "./test/lab";
import { lab, writes } from "./test/server";

const open = (path: string) =>
  render(
    <MemoryRouter initialEntries={[`/operations/op-1/${path}`]}>
      <App />
    </MemoryRouter>,
  );

const discover = () => {
  lab.hosts.push({ ...host("found"), hostname: null, observed_name: "svc@edge", review_status: "discovered", evidence_source: "my ligolo" });
  lab.interfaces.push({ ...iface("i-found", "found", "n1", "10.0.0.77"), review_status: "discovered" });
  lab.routes.push({ ...route("r-found", "found", null, "0.0.0.0/0"), review_status: "discovered" });
};

describe("review", () => {
  it("accepts a discovered host together with its interfaces and routes", async () => {
    discover();
    open("discovery");
    await userEvent.click(await screen.findByRole("checkbox", { name: "Choose svc@edge" }));
    await userEvent.click(screen.getByRole("button", { name: "Accept" }));
    expect(await screen.findByText("Nothing is waiting for review")).toBeVisible();
    expect(writes[0].body).toEqual({
      operation_id: "op-1",
      action: "accept",
      items: [{ type: "host", id: "found" }, { type: "interface", id: "i-found" }, { type: "route", id: "r-found" }],
    });
  });

  it("shows both values when a source disagrees, and lets the operator keep theirs", async () => {
    lab.observations.push({
      ...observation("o1", "tunnel", "t1"),
      conflicts: { listener_port: { recorded: 1080, reported: 9050, dismissed: false } },
    });
    open("discovery");
    expect(await screen.findByText(/recorded as/)).toHaveTextContent("listener port: recorded as 1080, but my ligolo reports 9050.");
    await userEvent.click(screen.getByRole("button", { name: "Keep recorded" }));
    await waitFor(() => expect(screen.queryByText(/recorded as/)).not.toBeInTheDocument());
    expect(writes[0]).toEqual({ method: "POST", path: "/observations/o1/settle", body: { field: "listener_port", use: "recorded" } });
  });
});

describe("scans", () => {
  it("cannot authorise a range without saying it is authorised", async () => {
    open("discovery?tab=scan");
    await userEvent.click(await screen.findByRole("button", { name: "Authorise a range" }));
    const dialog = screen.getByRole("dialog");
    await userEvent.type(within(dialog).getByLabelText("Range"), "10.9.0.0/24");
    await userEvent.type(within(dialog).getByLabelText("Never contact"), "10.9.0.1{enter}10.9.0.8/29");
    await userEvent.click(within(dialog).getByRole("button", { name: "Authorise range" }));
    expect(writes).toEqual([]);
    await userEvent.click(within(dialog).getByRole("checkbox"));
    await userEvent.click(within(dialog).getByRole("button", { name: "Authorise range" }));
    expect(await screen.findByText("10.9.0.0/24")).toBeVisible();
    expect(writes[0].body).toMatchObject({ cidr: "10.9.0.0/24", exclusions: ["10.9.0.1", "10.9.0.8/29"], authorised: true });
  });

  it("shows progress and stops a running scan", async () => {
    lab.scopes.push(scope("s1", "192.168.1.0/24", "n1"));
    lab.jobs.push(job("j1", "running"));
    open("discovery?tab=scan");
    expect(await screen.findByRole("progressbar")).toHaveAttribute("aria-valuenow", "100");
    expect(screen.getByRole("button", { name: "Set up a scan" })).toBeDisabled();
    await userEvent.click(screen.getByRole("button", { name: "Stop" }));
    expect(await screen.findByRole("button", { name: "Stopping…" })).toBeDisabled();
  });

  it("says why a scan failed", async () => {
    lab.jobs.push({ ...job("j1", "failed"), error: "The backend restarted while this was running." });
    open("discovery?tab=scan");
    expect(await screen.findByText("The backend restarted while this was running.")).toBeVisible();
    expect(screen.queryByText(/addresses answered/)).not.toBeInTheDocument();
  });
});

describe("tunnel tools", () => {
  it("connects Chisel by log file, and sends no password", async () => {
    open("discovery?tab=tools");
    await userEvent.click(await screen.findByRole("button", { name: "Connect a tool" }));
    const dialog = screen.getByRole("dialog");
    await userEvent.selectOptions(await within(dialog).findByLabelText("Tool"), "chisel");
    await userEvent.type(within(dialog).getByLabelText("Address"), "http://127.0.0.1:9000");
    await userEvent.selectOptions(within(dialog).getByLabelText("Server runs on"), "operator");
    await userEvent.selectOptions(within(dialog).getByLabelText("Server log"), "chisel.log");
    await userEvent.click(within(dialog).getByRole("button", { name: "Connect" }));
    await waitFor(() => expect(writes).toHaveLength(1));
    expect(writes[0].body).toEqual({
      operation_id: "op-1", kind: "chisel", name: "Chisel", host_id: "operator", interval_seconds: 15,
      config: { url: "http://127.0.0.1:9000", verify_tls: true, log_file: "chisel.log" },
    });
  });

  it("explains an unreachable tool everywhere it matters, without calling its tunnels down", async () => {
    lab.integrations.push({ ...integration("g1", "offline"), last_error: "Connection refused" });
    open("discovery?tab=tools");
    expect(await screen.findByText("Connection refused")).toBeVisible();
    expect(screen.getByText(/are now unknown\. They may still be working/)).toBeVisible();
  });

  it("raises it on the Overview", async () => {
    lab.integrations.push({ ...integration("g1", "offline"), last_error: "Connection refused" });
    const silent = alert("a1", {
      kind: "tool_silent", severity: "warning", subject_type: "integration", subject_id: "g1",
      summary: "my ligolo does not answer. Its tunnel is unknown for now, which does not mean disconnected.",
    });
    lab.alerts = [silent];
    lab.attention = [attention(silent, { context: ["Connection refused"], actions: [] })];
    open("overview");
    const section = within(await screen.findByRole("region", { name: "Needs attention" }));
    expect(await section.findByText(/my ligolo does not answer.*does not mean disconnected/)).toBeVisible();
    expect(section.getByText("Connection refused")).toBeVisible();
  });
});

describe("evidence", () => {
  it("shows a host's observed name without claiming it is the hostname", async () => {
    discover();
    lab.observations.push({ ...observation("o1", "host", "found"), data: { details: { session_id: "5f0c", running: true } } });
    open("hosts?sel=host:found");
    expect(await screen.findByRole("heading", { name: "svc@edge" })).toBeVisible();
    expect(screen.getByText(/Hostname not identified/)).toBeVisible();
    expect(screen.getByRole("cell", { name: "0.0.0.0/0" })).toBeVisible();
    expect(await screen.findByText("5f0c")).toBeVisible();
  });

  it("says when a record was only entered by hand", async () => {
    open("topology?sel=tunnel:t1");
    expect(await screen.findByText("Entered by hand. No tool or scan has reported it.")).toBeVisible();
  });
});

describe("topology", () => {
  it("hides kinds of object and names what is left", async () => {
    open("topology");
    await screen.findByTestId("network:n1");
    await userEvent.click(screen.getByText("Filter"));
    await userEvent.click(screen.getByRole("checkbox", { name: "Networks" }));
    expect(screen.queryByTestId("network:n1")).not.toBeInTheDocument();
    expect(screen.getByText("3 of 5")).toBeVisible();
    await userEvent.click(screen.getByRole("button", { name: "Show everything" }));
    expect(screen.getByTestId("network:n1")).toBeInTheDocument();
  });

  it("brings a hidden object back when it is asked for by name", async () => {
    open("topology?hide=network");
    await userEvent.type(await screen.findByRole("searchbox"), "192.168.1.0");
    await userEvent.click(screen.getAllByRole("button", { name: /192\.168\.1\.0.*network/ })[0]);
    expect(await screen.findByTestId("network:n1")).toBeInTheDocument();
  });

  it("opens a selected host's own workspace", async () => {
    open("topology?sel=host:pivot");
    const panel = await screen.findByRole("complementary", { name: "Selected object" });
    const link = within(panel).getAllByRole("link").find((item) => item.getAttribute("href")?.includes("/hosts?sel=host%3Apivot"));
    expect(link).toBeDefined();
  });
});

it("describes discovery events in words", async () => {
  const at = "2026-01-10T09:00:00Z";
  const event = (id: number, event_type: string, payload: Record<string, unknown>) => ({
    id, operation_id: "op-1", event_type, payload, source: "adapter" as const, actor: null, entity_type: null, entity_id: null, occurred_at: at, ingested_at: at,
  });
  lab.events = [
    event(3, "integration_offline", { name: "my ligolo", error: "refused" }),
    event(2, "discovery_completed", { kind: "remote", target: "10.9.0.0/24", result: { created: 3, answered: 2 }, error: null }),
    event(1, "record_changed", { entity_type: "tunnel", entity_id: "t1", name: "operator → pivot", source_name: "my ligolo", changes: { state: {} } }),
  ];
  open("events?type=discovery");
  expect(await screen.findByText("Scan of 10.9.0.0/24 finished: 2 answered, 3 new")).toBeVisible();
  await userEvent.selectOptions(screen.getByLabelText("Show"), "tools");
  expect(screen.getByText("my ligolo is offline. Its tunnels are now unknown")).toBeVisible();
  await userEvent.selectOptions(screen.getByLabelText("Show"), "observations");
  expect(screen.getByText("Tunnel operator → pivot changed by my ligolo: state")).toBeVisible();
});
