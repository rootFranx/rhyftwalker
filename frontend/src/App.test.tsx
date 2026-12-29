import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { QueryClient } from "@tanstack/react-query";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import App from "./App";
import { API, lab, server, traces, writes } from "./test/server";

const open = (path: string) =>
  render(
    <MemoryRouter initialEntries={[`/operations/op-1/${path}`]}>
      <App />
    </MemoryRouter>,
  );
const tone = (id: string) => screen.getByTestId(id).dataset.tone;

describe("workspaces", () => {
  it("Overview reports reach and what would be lost", async () => {
    open("overview");
    // db is only behind one open port, which is no route to the host.
    expect(await screen.findByText("1 of 2 other hosts")).toBeVisible();
    const kinds = within(screen.getByRole("list", { name: "Hosts by kind of route" }));
    expect(kinds.getAllByRole("listitem").map((item) => item.textContent)).toEqual(["Complete route: 1", "Single port only: 1"]);
    expect(screen.queryByText(/every recorded host/)).not.toBeInTheDocument();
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
    // The network it crosses belongs to the route too.
    expect(tone("network:n1")).toBe("highlighted");
    expect(tone("interface:i1")).toBe("highlighted");
    expect(tone("network:n2")).toBe("dimmed");
    expect(within(screen.getByRole("complementary", { name: "Route" })).getByText("pivot leads to n1.")).toBeVisible();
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

  it("Topology shows where a blocked route is broken", async () => {
    open("topology?from=operator&to=db");
    await userEvent.click(await screen.findByRole("button", { name: "Blocked 1" }));
    await waitFor(() => expect(tone("tunnel:t2")).toBe("critical"));
    expect(tone("tunnel:t1")).toBe("dimmed");
    expect(screen.getByText("The second tunnel is disconnected.")).toBeVisible();
  });

  it("Route Intelligence explains a route, what it rests on and its weak points", async () => {
    open("routes?from=operator&to=db");
    expect(await screen.findByText("1 route from operator to db")).toBeVisible();
    expect(screen.getByText("Worked out from the records, best first. Nothing was sent to test it.")).toBeVisible();
    const [steps] = screen.getAllByRole("list", { name: "Steps" });
    expect(within(steps).getAllByRole("listitem").length).toBeGreaterThanOrEqual(3);
    expect(within(steps).getByText("TCP only.")).toBeVisible();
    expect(within(steps).getByRole("link", { name: "tunnel t1" })).toHaveAttribute("href", "/operations/op-1/topology?sel=tunnel%3At1");
    expect(screen.getByText("1 route is blocked")).toBeVisible();
    expect(await screen.findByRole("cell", { name: /pivot → db, chisel socks/ })).toBeVisible();
  });

  it("Route Intelligence finds an address, and keeps two meanings of it apart", async () => {
    const [first] = lab.trace.interpretations;
    lab.trace.ambiguous = true;
    lab.trace.interpretations = [
      { ...first, label: "192.168.1.5, pivot on branch A", host_id: "pivot" },
      {
        ...first, label: "192.168.1.5, db on branch B", outcome: "unreachable", routes: [], unavailable: [],
        reasons: [{ code: "no_way_into_network", message: "Nobody else is on branch B.", remedy: "Record a pivot.", refs: [], actions: [] }],
      },
    ];
    open("routes?from=operator");
    await userEvent.type(await screen.findByRole("searchbox", { name: "Destination by name, address or range" }), "192.168.1.5");
    await userEvent.type(screen.getByRole("spinbutton", { name: "Port" }), "443");
    await userEvent.click(screen.getByRole("button", { name: "Trace" }));
    expect(await screen.findByText(/192.168.1.5 fits 2 records/)).toBeVisible();
    const unreachable = screen.getByRole("region", { name: "192.168.1.5, db on branch B" });
    expect(within(unreachable).getByText("Nobody else is on branch B.")).toBeVisible();
    expect(within(unreachable).getByText("Record a pivot.")).toBeVisible();
    expect(traces.at(-1)).toContain("source=host%3Aoperator&destination=192.168.1.5&k=5&port=443");
    const typed = () => screen.getByRole("searchbox", { name: "Destination by name, address or range" });
    expect(typed()).toHaveValue("192.168.1.5");
    await userEvent.selectOptions(screen.getByLabelText("to"), "db");
    expect(typed()).toHaveValue("");
  });

  it("Route Intelligence lists what can be reached, and how far each can be trusted", async () => {
    open("routes?from=operator");
    expect(await screen.findByText("operator has complete routes to 1 of 2 other hosts")).toBeVisible();
    expect(screen.getByRole("row", { name: /db single port tcp\/443/ })).toBeVisible();
    expect(screen.getByRole("row", { name: /branch A \(192.168.1.0\/24\) uncertain/ })).toBeVisible();
    await userEvent.click(screen.getByRole("button", { name: "no route 1" }));
    expect(screen.queryByRole("row", { name: /db single port/ })).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Trace to branch B (192.168.1.0/24)" }));
    await waitFor(() => expect(traces.at(-1)).toContain("destination=network%3An2"));
  });

  it("Hosts keeps full, uncertain, single-port and missing routes apart", async () => {
    const extra = ["files", "web", "vault"].map((id) => ({ ...lab.hosts[2], id, hostname: id }));
    lab.hosts.push(...extra);
    const item = (id: string, outcome: string, certain: boolean, ports: string[] = []) => ({
      id, outcome, certain, basis: "configured", freshness: "undated", as_of: null, tunnel_ids: [], ports,
    });
    server.use(
      http.get(`${API}/routes/reach`, () =>
        HttpResponse.json({
          source: { type: "host", id: "operator", name: "operator" },
          hosts: [
            item("operator", "reachable", true), item("pivot", "reachable", true), item("db", "port_only", true, ["tcp/443"]),
            item("files", "port_only", false, ["udp/53"]), item("web", "uncertain", false), item("vault", "unreachable", false),
          ],
          networks: [],
        }),
      ),
    );
    open("hosts?sel=host:operator");
    const section = within(await screen.findByRole("region", { name: "Complete routes to 1 of 5 other hosts" }));
    const group = (name: string) => section.getByText(name).closest("dt")?.nextElementSibling?.textContent;
    expect(group("Complete route: 1")).toBe("pivot");
    expect(group("Uncertain: 1")).toBe("web");
    expect(group("Single port only: 2")).toBe("dbtcp/443filesudp/53, uncertain");
    expect(group("No route: 1")).toBe("vault");
  });

  it("asks about routes again only when a record changed", async () => {
    const mount = vi.spyOn(QueryClient.prototype, "mount");
    open("routes?from=operator&to=db");
    await screen.findByText("1 route from operator to db");
    const client = mount.mock.contexts[0] as QueryClient;
    const asked = traces.length;
    await client.refetchQueries({ predicate: (query) => query.queryKey.length === 3 });
    expect(traces).toHaveLength(asked);
    lab.tunnels[0].state = "unknown";
    await client.refetchQueries({ predicate: (query) => query.queryKey.length === 3 });
    await waitFor(() => expect(traces).toHaveLength(asked + 1));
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
    await waitFor(() => expect(screen.queryByText("Host pivot recorded")).not.toBeInTheDocument());
    expect(screen.getByText("1 event matches")).toBeVisible();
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
        body: { hostname: "web-01", primary_role: "target", is_important: false, evidence_source: "manual", operation_id: "op-1" },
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
