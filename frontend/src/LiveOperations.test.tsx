import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it } from "vitest";
import App from "./App";
import { listen, type LiveStatus } from "./api/stream";
import type { Action, OperationEvent } from "./api/types";
import { alert, attention, event, host, route, scope, trace } from "./test/lab";
import { API, lab, live, searches, server, writes } from "./test/server";

const open = (path: string) =>
  render(
    <MemoryRouter initialEntries={[`/operations/op-1/${path}`]}>
      <App />
    </MemoryRouter>,
  );
const dialog = async () => within(await screen.findByRole("dialog"));
const status = () => screen.getByRole("status", { name: "Live updates" });

describe("live updates", () => {
  it("shows a change without a reload, and says that it is live", async () => {
    open("hosts");
    await waitFor(() => expect(status()).toHaveTextContent("Live"));
    await screen.findByRole("button", { name: /^db/ });
    lab.hosts.push(host("late"));
    act(() => live.send("change", event(3, "host_added", { host_id: "late" }), 3));
    expect(await screen.findByRole("button", { name: /^late/ }, { timeout: 2000 })).toBeVisible();
  });

  it("continues after the last event once the connection is back, and says meanwhile that it is not live", async () => {
    open("hosts");
    await waitFor(() => expect(live.open.size).toBe(1));
    act(() => live.send("change", event(7, "x", {}), 7));
    await waitFor(() => expect(status()).toHaveTextContent("Live"));
    live.cursor = 7;
    act(() => live.drop());
    await waitFor(() => expect(status()).toHaveTextContent("Not live, checking every 10 s"));
    await waitFor(() => expect(status()).toHaveTextContent(/^Live$/), { timeout: 4000 });
    expect(live.asked).toEqual([null, "7"]);
  });

  it("asks about routes again when a record changed, not at every event", async () => {
    const asked: string[] = [];
    server.events.on("request:start", ({ request }) => void (request.url.includes("/routes/trace") && asked.push(request.url)));
    const reads: string[] = [];
    server.events.on("request:start", ({ request }) => void (request.url.includes("/tunnels?") && reads.push(request.url)));
    open("routes?from=operator&to=db");
    await screen.findByText("1 route from operator to db");
    await waitFor(() => expect(reads.length).toBeGreaterThan(1)); // once more when live
    const before = reads.length;
    act(() => live.send("change", event(3, "alert_acknowledged", {}), 3));
    await waitFor(() => expect(reads.length).toBeGreaterThan(before), { timeout: 3000 });
    expect(asked).toHaveLength(1);
    lab.tunnels[0].state = "unknown";
    act(() => live.send("change", event(4, "tunnel_state_reported", {}), 4));
    await waitFor(() => expect(asked).toHaveLength(2), { timeout: 3000 });
    server.events.removeAllListeners();
  });

  it("says that the backend is out of reach instead of showing old records as current", async () => {
    server.use(http.get(`${API}/events/stream`, () => HttpResponse.error()));
    open("hosts");
    await waitFor(() => expect(status()).toHaveTextContent("Offline"));
  });

  it("falls back to asking when streams are refused", async () => {
    server.use(http.get(`${API}/events/stream`, () => HttpResponse.json({ detail: "no" }, { status: 503 })));
    open("hosts");
    await waitFor(() => expect(status()).toHaveTextContent("Not live, checking every 10 s"));
  });

  it("hears every event once, however the bytes arrive", async () => {
    const encoder = new TextEncoder();
    const wire =
      ": connected\n\n" +
      'id: 4\nevent: ready\ndata: {"cursor": 4, "reset": false}\n\n' +
      [5, 6, 6, 5, 9].map((id) => `id: ${id}\nevent: change\ndata: ${JSON.stringify(event(id, "ünï", {}))}\n\n`).join("") +
      "id: 12\nevent: beat\ndata: {}\n\n";
    const asked: (string | null)[] = [];
    server.use(
      http.get(`${API}/events/stream`, ({ request }) => {
        asked.push(new URL(request.url).searchParams.get("after"));
        const bytes = encoder.encode(wire);
        const body = new ReadableStream<Uint8Array>({
          start(stream) {
            // Cut anywhere, also within a letter.
            for (let i = 0; i < bytes.length; i += 7) stream.enqueue(bytes.slice(i, i + 7));
            stream.close();
          },
        });
        return new HttpResponse(body, { headers: { "Content-Type": "text/event-stream" } });
      }),
    );
    const heard: OperationEvent[] = [];
    const statuses: LiveStatus[] = [];
    const stop = listen("op-1", { onStatus: (s) => statuses.push(s), onReady: () => undefined, onChange: (e) => heard.push(e) });
    await waitFor(() => expect(statuses).toContain("polling"));
    expect(heard.map((e) => e.id)).toEqual([5, 6, 9]);
    expect(heard[0].event_type).toBe("ünï");
    await waitFor(() => expect(asked.length).toBeGreaterThan(1), { timeout: 3000 });
    // What concerned other operations is behind it too.
    expect(asked[1]).toBe("12");
    stop();
  });

  it("sends the session in a header and never in the address", async () => {
    const seen: Request[] = [];
    server.events.on("request:start", ({ request }) => void (request.url.includes("/events/stream") && seen.push(request)));
    open("hosts");
    await waitFor(() => expect(seen).toHaveLength(1));
    server.events.removeAllListeners();
    expect(seen[0].headers.get("Authorization")).toBe("Bearer test-session");
    expect(seen[0].url).not.toContain("test-session");
  });
});

describe("alerts", () => {
  const lose = () => {
    lab.alerts = [alert("a1")];
    lab.attention = [attention(lab.alerts[0])];
  };

  it.each(["overview", "hosts", "tunnels", "routes", "events", "discovery"])("are on the %s page until acknowledged", async (page) => {
    lose();
    open(page);
    const strip = await screen.findByRole("alert");
    expect(strip).toHaveTextContent("The tunnel operator → pivot is disconnected.");
    await userEvent.click(within(strip).getByRole("button", { name: "Acknowledge" }));
    await waitFor(() => expect(screen.queryByRole("alert")).not.toBeInTheDocument());
    // Seen is not the same as over.
    expect(screen.getByRole("button", { name: /Alerts 1 active, 0 not acknowledged/ })).toBeVisible();
    expect(writes).toEqual([
      { method: "POST", path: "/alerts/acknowledge", body: { operation_id: "op-1", alerts: [{ id: "a1", occurrence: 1 }] } },
    ]);
  });

  it("lead to the form that deals with them", async () => {
    lose();
    open("hosts");
    await userEvent.click(await screen.findByRole("button", { name: /^Alerts/ }));
    await userEvent.click((await dialog()).getByRole("button", { name: "Report its state" }));
    expect((await dialog()).getByRole("heading", { name: "Report tunnel state" })).toBeVisible();
  });

  it("keep recovered apart from closed", async () => {
    lab.alerts = [
      alert("a1", { status: "recovered", ended_at: "2026-01-10T10:00:00Z" }),
      alert("a2", { status: "closed", ended_at: "2026-01-10T10:00:00Z", summary: "db is gone" }),
    ];
    open("hosts");
    await userEvent.click(await screen.findByRole("button", { name: /^Alerts/ }));
    const drawer = await dialog();
    expect(await drawer.findByText(/^Recovered/)).toBeVisible();
    expect(drawer.getByText(/^Closed: no longer recorded or watched/)).toBeVisible();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("do not interrupt for records that are merely old", async () => {
    lab.attention = [attention(alert("a1", { kind: "stale", severity: "notice", summary: "db has not been seen for a while." }))];
    open("overview");
    expect(await screen.findByText("db has not been seen for a while.")).toBeVisible();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });
});

describe("needs attention", () => {
  it("shows what the backend found, and nothing about hosts that simply have no tunnel", async () => {
    lab.hosts.push(host("scanned-1", "target"), host("scanned-2", "target"));
    open("overview");
    expect(await screen.findByText(/^Nothing. No tunnel is lost/)).toBeVisible();
    expect(screen.queryByText(/no recorded tunnel in or out/)).not.toBeInTheDocument();
  });

  it("says why, and leads to a page with the right thing selected", async () => {
    lab.attention = [
      {
        ...attention(alert("a1", { kind: "host_unreachable", summary: "No route leads to db any more.", occurrences: 2 })),
        context: ["The last route went through operator → pivot."],
        actions: [{ label: "Look into the route", form: null, page: "routes", values: { from: "host:operator", to: "host:db" } }],
      },
    ];
    open("overview");
    const section = within(await screen.findByRole("region", { name: "Needs attention" }));
    expect(await section.findByText("The last route went through operator → pivot.")).toBeVisible();
    expect(section.getByText(/for the 2nd time/)).toBeVisible();
    await userEvent.click(section.getByRole("link", { name: "Look into the route" }));
    expect(await screen.findByText("1 route from operator to db")).toBeVisible();
  });
});

describe("routes by hand", () => {
  it("are recorded from the menu, into a tunnel that starts at the host", async () => {
    lab.tunnels[2] = { ...lab.tunnels[2], source_host_id: "operator", technology: "ligolo", tunnel_type: "other" };
    open("hosts");
    await screen.findByRole("searchbox");
    await userEvent.click(screen.getByText("Record"));
    await userEvent.click(screen.getByRole("button", { name: "Route" }));
    const form = await dialog();
    await userEvent.selectOptions(form.getByLabelText("On host"), "operator");
    await userEvent.selectOptions(form.getByLabelText("Leads to network"), "n2");
    expect(form.getByLabelText("Destination")).toHaveValue("192.168.1.0/24");
    await userEvent.selectOptions(form.getByLabelText("Goes"), "tunnel");
    await userEvent.selectOptions(form.getByLabelText("Tunnel"), "t3");
    await userEvent.type(form.getByLabelText("Metric"), "10");
    await userEvent.selectOptions(form.getByLabelText("Lets through"), "tcp");
    await userEvent.click(form.getByRole("button", { name: "Record route" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    expect(writes).toEqual([
      {
        method: "POST",
        path: "/routing-entries",
        body: {
          host_id: "operator", destination: "192.168.1.0/24", gateway: null, tunnel_id: "t3", interface_name: null,
          metric: 10, network_id: "n2", protocol: "tcp", evidence_source: "manual",
        },
      },
    ]);
  });

  it("keep the destination a source reported", async () => {
    lab.routes = [{ ...route("r1", "operator", "n1", "192.168.1.0/24"), gateway: "10.0.0.1", last_observed_at: "2026-01-10T09:00:00Z" }];
    open("hosts?sel=host:operator");
    await userEvent.click(await screen.findByRole("button", { name: "Edit the route to 192.168.1.0/24" }));
    const form = await dialog();
    expect(form.queryByLabelText("Destination")).not.toBeInTheDocument();
    expect(form.getByLabelText("Gateway")).toHaveValue("10.0.0.1");
    await userEvent.type(form.getByLabelText("Metric"), "5");
    await userEvent.click(form.getByRole("button", { name: "Save route" }));
    await waitFor(() => expect(writes).toHaveLength(1));
    expect(writes[0].body).not.toHaveProperty("destination");
  });

  /** Everything the backend can suggest, with values it would send. */
  const SUGGESTED: [Omit<Action, "page">, string, Record<string, string>][] = [
    [{ label: "Record the route into it", form: "route", values: { host_id: "operator", tunnel_id: "t3", destination: "10.5.0.0/24", protocol: "udp" } }, "Record a route", { "On host": "operator", Destination: "10.5.0.0/24", Tunnel: "t3", "Lets through": "udp" }],
    [{ label: "Correct the route", form: "route-edit", values: { id: "r1", network_id: "n2" } }, "Edit route", { "Leads to network": "n2", Destination: "192.168.1.0/24" }],
    [{ label: "Record a tunnel", form: "tunnel", values: { source_host_id: "operator", target_host_id: "db", tunnel_type: "other", technology: "ligolo" } }, "Record a tunnel", { "Source host": "operator", "Target host": "db", Type: "other", Technology: "ligolo" }],
    [{ label: "Correct the tunnel", form: "tunnel-edit", values: { id: "t1" } }, "Edit tunnel", { "Source host": "operator", "Target host": "pivot", Technology: "chisel" }],
    [{ label: "Report its state", form: "tunnel-state", values: { id: "t1" } }, "Report tunnel state", { "Reported by": "manual" }],
    [{ label: "Record an interface", form: "interface", values: { host_id: "db", network_id: "n1", interface_name: "tun0" } }, "Record an interface", { Host: "db", Network: "n1", "Interface name": "tun0" }],
    [{ label: "Correct the interface", form: "interface-edit", values: { id: "i1" } }, "Edit interface", { Network: "n1" }],
    [{ label: "Record the host", form: "host", values: { ip_address: "192.168.1.9", network_id: "n1", primary_role: "pivot" } }, "Record a host", { "IP address": "192.168.1.9", Network: "n1", Role: "pivot" }],
    [{ label: "Edit the host", form: "host-edit", values: { id: "db" } }, "Edit host", { Hostname: "db", Role: "target" }],
    [{ label: "Merge the two networks", form: "network-merge", values: { id: "n1", duplicate_id: "n2" } }, "Merge two networks", { "The same network as": "n2" }],
    [{ label: "Edit the network", form: "network-edit", values: { id: "n1" } }, "Edit network", { Label: "branch A" }],
    [{ label: "Edit the engagement", form: "engagement", values: {} }, "Edit engagement", { Client: "" }],
  ];
  it.each(SUGGESTED)("open from advice with what is known filled in: %o", async (action, title, fields) => {
    lab.tunnels[2] = { ...lab.tunnels[2], source_host_id: "operator", technology: "ligolo", tunnel_type: "other" };
    lab.routes = [route("r1", "operator", "n1", "192.168.1.0/24")];
    const answer = trace();
    answer.interpretations[0] = {
      ...answer.interpretations[0], outcome: "unreachable", routes: [], unavailable: [],
      reasons: [{ code: "x", message: "It does not work.", remedy: "Do this.", refs: [], actions: [{ ...action, page: null }] }],
    };
    lab.trace = answer;
    open("routes?from=operator&to=db");
    await userEvent.click(await screen.findByRole("button", { name: action.label }));
    const form = await dialog();
    expect(form.getByRole("heading", { name: title })).toBeVisible();
    for (const [label, value] of Object.entries(fields)) expect(form.getByLabelText(label)).toHaveValue(value);
  });

  it("are not offered for change in an archived operation", async () => {
    lab.operation.status = "archived";
    open("routes?from=operator&to=db");
    expect((await screen.findAllByText("Bring it back up."))[0]).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Report its state" })).not.toBeInTheDocument();
  });
});

describe("engagement", () => {
  it("is edited as a whole and shown on the overview", async () => {
    open("overview");
    await userEvent.click(await screen.findByRole("button", { name: "Edit engagement" }));
    const form = await dialog();
    await userEvent.type(form.getByLabelText("Client"), "Acme");
    await userEvent.type(form.getByLabelText("Ends on"), "2026-02-01");
    await userEvent.type(form.getByLabelText("Included ranges"), "10.0.0.0/8\n192.168.1.0/24");
    await userEvent.type(form.getByLabelText("Excluded ranges"), "10.0.0.1");
    await userEvent.click(form.getByRole("button", { name: "Save engagement" }));
    const section = within(await screen.findByRole("region", { name: "Engagement" }));
    expect(await section.findByText("Acme")).toBeVisible();
    expect(section.getByText("192.168.1.0/24")).toBeVisible();
    expect(writes[0]).toEqual({
      method: "PATCH",
      path: "/operations/op-1",
      body: {
        client: "Acme", reference: null, description: null, starts_on: null, ends_on: "2026-02-01",
        included_ranges: ["10.0.0.0/8", "192.168.1.0/24"], excluded_ranges: ["10.0.0.1"], rules_of_engagement: null, notes: null,
      },
    });
  });

  it("warns before a range is authorised that would be refused", async () => {
    lab.operation.included_ranges = ["10.0.0.0/8"];
    open("discovery?tab=scan");
    await userEvent.click(await screen.findByRole("button", { name: "Authorise a range" }));
    const form = await dialog();
    await userEvent.type(form.getByLabelText("Range"), "172.16.0.0/24");
    await userEvent.tab();
    expect(await form.findByText(/This would be refused. 172.16.0.0\/24 is outside/)).toBeVisible();
  });

  it("marks a range that has since fallen outside, and hosts that are excluded", async () => {
    lab.scopes = [scope("s1", "192.168.1.0/24", "n1")];
    lab.scopeReport = { ...lab.scopeReport, scan_ranges: [{ id: "s1", standing: "outside" }], hosts: [{ id: "db", standing: "excluded" }] };
    const { unmount } = open("discovery?tab=scan");
    expect(await screen.findByText("Outside the engagement")).toBeVisible();
    unmount();
    open("hosts?sel=host:db");
    expect(await screen.findByText("Excluded from the engagement")).toBeVisible();
  });
});

describe("event search", () => {
  it("asks the server, so that older events are found too", async () => {
    open("events");
    await screen.findByText("Host pivot recorded");
    await userEvent.type(screen.getByRole("searchbox", { name: "Search all events" }), "pivot{Enter}");
    await waitFor(() => expect(searches.at(-1)?.get("q")).toBe("pivot"));
    await userEvent.selectOptions(screen.getByLabelText("Show"), "alerts");
    await waitFor(() => expect(searches.at(-1)?.getAll("event_type")).toContain("alert_recovered"));
    expect(await screen.findByText("No event in the whole log matches")).toBeVisible();
    await userEvent.selectOptions(screen.getByLabelText("from"), "user");
    await waitFor(() => expect(searches.at(-1)?.get("source")).toBe("user"));
    await userEvent.click(screen.getByRole("button", { name: "Clear" }));
    expect(await screen.findByText("Host pivot recorded")).toBeVisible();
    expect(screen.getByText("2 events")).toBeVisible();
    expect(screen.getByRole("searchbox", { name: "Search all events" })).toHaveValue("");
  });

  it("covers whole local days", async () => {
    open("events?since=2026-01-10&until=2026-01-10");
    await waitFor(() => expect(searches.length).toBeGreaterThan(0));
    const [since, until] = ["since", "until"].map((name) => new Date(searches.at(-1)!.get(name)!));
    expect([since.getHours(), since.getDate(), until.getHours(), until.getDate()]).toEqual([0, 10, 0, 11]);
  });
});
