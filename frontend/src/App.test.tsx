import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it } from "vitest";
import App from "./App";
import { API, lab, server, writes } from "./test/server";

const open = (path: string) =>
  render(
    <MemoryRouter initialEntries={[`/operations/op-1/${path}`]} future={{ v7_startTransition: true, v7_relativeSplatPath: true }}>
      <App />
    </MemoryRouter>,
  );
const tone = (id: string) => screen.getByTestId(id).dataset.tone;

describe("workspaces", () => {
  it("Overview reports reach and what would be lost", async () => {
    open("overview");
    expect(await screen.findByText("2 of 2 other hosts")).toBeVisible();
    expect(await screen.findByText("Tunnel pivot → db")).toBeVisible();
    expect(screen.getByText("3 hosts, 2 networks, 3 tunnels and 1 dependency recorded")).toBeVisible();
  });

  it("Overview offers a first step when nothing is recorded", async () => {
    Object.assign(lab, { hosts: [], networks: [], interfaces: [], tunnels: [], dependencies: [] });
    open("overview");
    expect(await screen.findByText("This operation has no hosts yet")).toBeVisible();
  });

  it("Topology falls back to 2D without WebGL and selects one of two parallel tunnels", async () => {
    open("topology");
    await userEvent.click(await screen.findByTestId("tunnel:t2"));
    const panel = screen.getByRole("complementary", { name: "Selected object" });
    expect(within(panel).getByText("t2")).toBeVisible();
    expect(within(panel).getByText("Parallel tunnels (1)")).toBeVisible();
    expect(tone("tunnel:t2")).toBe("selected");
    expect(tone("tunnel:t1")).toBe("normal");
    expect(screen.getByText(/WebGL is not available/)).toBeVisible();
  });

  it("Topology highlights the backend's route and single points of failure", async () => {
    open("topology?from=operator&to=db");
    await waitFor(() => expect(tone("tunnel:t1")).toBe("highlighted"));
    expect(tone("tunnel:t2")).toBe("dimmed");
    await userEvent.click(screen.getByRole("checkbox", { name: "Single points of failure" }));
    await waitFor(() => expect(tone("tunnel:t3")).toBe("critical"));
    expect(screen.getByText("2 found")).toBeVisible();
  });

  it("Hosts filters by address and opens a record", async () => {
    open("hosts");
    await userEvent.type(await screen.findByRole("searchbox"), "192.168.1.5");
    expect(screen.queryByRole("button", { name: /operator/ })).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: /^db/ }));
    expect(await screen.findByRole("heading", { name: "db" })).toBeVisible();
    expect(screen.getByRole("link", { name: "branch B (192.168.1.0/24)" })).toBeVisible();
  });

  it("Tunnels groups parallel tunnels and filters by state", async () => {
    open("tunnels");
    expect(await screen.findByText("(2 parallel)")).toBeVisible();
    await userEvent.click(screen.getByRole("button", { name: /^unknown/ }));
    expect(screen.getAllByRole("button", { name: /show details/ })).toHaveLength(1);
  });

  it("Route Intelligence lists routes with cost and weak points", async () => {
    open("routes?from=operator&to=db");
    expect(await screen.findByText("1 route from operator to db")).toBeVisible();
    expect(await screen.findByRole("cell", { name: /pivot → db, chisel socks/ })).toBeVisible();
  });

  it("Dependencies shows what a failure takes down", async () => {
    open("dependencies");
    await userEvent.click(await screen.findByTestId("tunnel:t1"));
    expect(await screen.findByText("1 more tunnel goes down")).toBeVisible();
    expect(tone("tunnel:t3")).toBe("critical");
  });

  it("Events flags a report that was logged but not applied", async () => {
    open("events");
    expect(await screen.findByText(/Not applied: a newer report says connected/)).toBeVisible();
    await userEvent.selectOptions(screen.getByRole("combobox", { name: "Show" }), "rejected");
    expect(screen.queryByText("Host pivot recorded")).not.toBeInTheDocument();
  });
});

describe("recording", () => {
  it("records a host and shows it without a reload", async () => {
    open("hosts");
    await screen.findByRole("searchbox");
    await userEvent.click(screen.getByText("Record"));
    await userEvent.click(screen.getByRole("button", { name: "Host" }));
    await userEvent.type(screen.getByLabelText("Hostname"), "web-01");
    await userEvent.selectOptions(screen.getByLabelText("Role"), "target");
    await userEvent.click(screen.getByRole("button", { name: "Record host" }));
    expect(await screen.findByRole("button", { name: /web-01/ })).toBeVisible();
    expect(writes).toEqual([
      {
        method: "POST",
        path: "/hosts",
        body: { hostname: "web-01", primary_role: "target", evidence_source: "manual", operation_id: "op-1" },
      },
    ]);
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("keeps the form open and shows the server's reason when a write is refused", async () => {
    server.use(http.post(`${API}/hosts`, () => HttpResponse.json({ detail: "Operation not found" }, { status: 404 })));
    open("hosts");
    await screen.findByRole("searchbox");
    await userEvent.click(screen.getByText("Record"));
    await userEvent.click(screen.getByRole("button", { name: "Host" }));
    await userEvent.click(screen.getByRole("button", { name: "Record host" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Operation not found");
    expect(screen.getByRole("dialog")).toBeVisible();
  });

  it("explains a state report that was logged but not applied", async () => {
    open("tunnels?sel=tunnel:t1");
    await userEvent.click(await screen.findByRole("button", { name: "Report state" }));
    const dialog = screen.getByRole("dialog");
    await userEvent.click(within(dialog).getByRole("radio", { name: "disconnected" }));
    await userEvent.click(within(dialog).getByRole("button", { name: "Report state" }));
    expect(await within(dialog).findByText(/Logged, but not applied/)).toBeVisible();
    expect(writes[0]).toEqual({
      method: "PATCH",
      path: "/tunnels/t1/state",
      body: { state: "disconnected", source: "user", reporter: "manual" },
    });
  });
});

describe("failures", () => {
  it("offers a retry when the infrastructure cannot be loaded", async () => {
    server.use(http.get(`${API}/tunnels`, () => HttpResponse.json({ detail: "no such table" }, { status: 400 })));
    open("overview");
    expect(await screen.findByRole("alert")).toHaveTextContent("no such table");
    server.resetHandlers();
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByText("Needs attention")).toBeVisible();
  });
});
