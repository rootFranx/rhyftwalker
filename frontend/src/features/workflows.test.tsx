import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import App from "../App";
import { host, iface, observation } from "../test/lab";
import { API, lab, server, writes } from "../test/server";

const open = (path: string) =>
  render(
    <MemoryRouter initialEntries={[`/operations/op-1/${path}`]}>
      <App />
    </MemoryRouter>,
  );
const press = (name: string | RegExp) => userEvent.click(screen.getByRole("button", { name }));

/** Two hosts on branch A, so that there is something to fold. */
const withDesk = () => {
  lab.hosts.push(host("desk", "target"));
  lab.interfaces.push(iface("i9", "desk", "n1", "192.168.1.9"));
};

describe("the arrangement of the topology", () => {
  it("opens as it was left, and folding is saved", async () => {
    withDesk();
    lab.arrangement.folded = ["network:n1"];
    const { unmount } = open("topology");
    expect(await screen.findByTestId("network:n1")).toBeVisible();
    expect(screen.queryByTestId("host:desk")).not.toBeInTheDocument();
    await userEvent.click(screen.getByTestId("network:n1"));
    await press("Unfold");
    expect(await screen.findByTestId("host:desk")).toBeVisible();
    await waitFor(() => expect(lab.arrangement.folded).toEqual([]));
    unmount();
    open("topology");
    expect(await screen.findByTestId("host:desk")).toBeVisible();
  });

  it("is saved at once when the page is left", async () => {
    withDesk();
    const { unmount } = open("topology");
    await userEvent.click(await screen.findByTestId("network:n1"));
    await press("Fold");
    unmount();
    await waitFor(() => expect(lab.arrangement.folded).toEqual(["network:n1"]));
  });

  it("lets a pinned object go back", async () => {
    lab.arrangement.pins = { "host:operator": { x: 1, z: 2 }, "host:removed-since": { x: 3, z: 4 } };
    open("topology");
    await userEvent.click(await screen.findByTestId("host:operator"));
    await press("Unpin");
    // What is not drawn now keeps its place.
    await waitFor(() => expect(lab.arrangement.pins).toEqual({ "host:removed-since": { x: 3, z: 4 } }));
    expect(screen.queryByRole("button", { name: "Unpin" })).not.toBeInTheDocument();
  });

  it("finds a host inside a folded network by unfolding it", async () => {
    withDesk();
    lab.arrangement.folded = ["network:n1"];
    open("topology");
    await screen.findByTestId("network:n1");
    await userEvent.type(screen.getByLabelText("Find a host, network or tunnel"), "desk");
    await press(/^desk/);
    expect(await screen.findByTestId("host:desk")).toHaveAttribute("data-tone", "selected");
  });

  it("walks a route step by step", async () => {
    open("topology?from=operator&to=db");
    await userEvent.click(await screen.findByRole("button", { name: "Walk it" }));
    await waitFor(() => expect(screen.getByTestId("tunnel:t1").dataset.tone).toBe("selected"));
    await press("Next");
    await waitFor(() => expect(screen.getByTestId("interface:i1").dataset.tone).toBe("selected"));
    expect(screen.getByTestId("tunnel:t1").dataset.tone).toBe("highlighted");
  });
});

describe("evidence on a host", () => {
  it("shows open ports with who saw them, and says when the host fell silent", async () => {
    lab.observations = [
      { ...observation("o1", "host", "pivot"), source_name: "scan of branch A", data: { fields: {}, details: { open_ports: [22, 443], refused_ports: [23] } }, missing_since: "2026-01-11T09:00:00Z" },
    ];
    open("hosts?sel=host:pivot");
    const ports = await screen.findByRole("list", { name: "Open ports" });
    expect(within(ports).getAllByRole("listitem").map((item) => item.textContent)).toEqual(["22", "443"]);
    expect(screen.getAllByText(/scan of branch A/).length).toBeGreaterThan(0);
    expect(screen.getByText(/these may be closed now/)).toBeVisible();
  });

  it("tells not scanned from nothing open", async () => {
    open("hosts?sel=host:pivot");
    expect(await screen.findByText("No scan has looked at this host.")).toBeVisible();
  });

  it("shows both values of a conflict", async () => {
    lab.observations = [
      { ...observation("o1", "host", "pivot"), conflicts: { hostname: { recorded: "pivot", reported: "edge-7", first_seen_at: "2026-01-10T09:00:00Z" } } } as never,
    ];
    open("hosts?sel=host:pivot");
    expect((await screen.findAllByText(/edge-7/)).length).toBeGreaterThan(0);
  });
});

describe("notes", () => {
  it("are written, changed and removed on a record", async () => {
    server.use(
      http.post(`${API}/notes`, async ({ request }) => {
        const sent = (await request.json()) as { entity_type: "host"; entity_id: string; body: string };
        const note = { ...sent, id: "x1", operation_id: "op-1", author: "browser", created_at: "2026-01-10T09:00:00Z", edited_at: null };
        lab.notes.push(note);
        return HttpResponse.json(note, { status: 201 });
      }),
      http.patch(`${API}/notes/x1`, async ({ request }) => {
        Object.assign(lab.notes[0], await request.json(), { edited_at: "2026-01-11T09:00:00Z" });
        return HttpResponse.json(lab.notes[0]);
      }),
      http.delete(`${API}/notes/x1`, () => {
        lab.notes.length = 0;
        return new HttpResponse(null, { status: 204 });
      }),
    );
    open("hosts?sel=host:pivot");
    await userEvent.click(await screen.findByRole("button", { name: "Add note" }));
    await userEvent.type(screen.getByRole("textbox", { name: "New note" }), "Reboots at night");
    await press("Save note");
    expect(await screen.findByText("Reboots at night")).toBeVisible();
    expect(lab.notes[0]).toMatchObject({ entity_type: "host", entity_id: "pivot" });
    await press("Edit note");
    await userEvent.type(screen.getByRole("textbox", { name: "Edit note" }), ", twice");
    await press("Save note");
    expect(await screen.findByText("Reboots at night, twice")).toBeVisible();
    await press("Remove note");
    await userEvent.click(within(screen.getByText("Remove it for good?").parentElement!).getByRole("button", { name: "Remove" }));
    await waitFor(() => expect(screen.queryByText("Reboots at night, twice")).not.toBeInTheDocument());
  });

  it("can only be read in an archived operation", async () => {
    lab.operation.status = "archived";
    lab.notes = [{ id: "x1", operation_id: "op-1", entity_type: "host", entity_id: "pivot", body: "Old news", author: null, created_at: "2026-01-10T09:00:00Z", edited_at: null }];
    open("hosts?sel=host:pivot");
    expect(await screen.findByText("Old news")).toBeVisible();
    expect(screen.queryByRole("button", { name: /note/i })).not.toBeInTheDocument();
  });
});

describe("report and export", () => {
  afterEach(() => vi.restoreAllMocks());

  it("asks the server to leave out what was ticked", async () => {
    const asked: string[] = [];
    server.use(
      http.get(`${API}/operations/op-1/*`, ({ request }) => {
        const { pathname, search } = new URL(request.url);
        if (!/export|report/.test(pathname)) return undefined;
        asked.push(pathname.split("/op-1")[1] + search);
        return HttpResponse.text("content");
      }),
    );
    URL.createObjectURL = vi.fn(() => "blob:x");
    URL.revokeObjectURL = vi.fn();
    vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => undefined);
    open("report");
    await userEvent.click(await screen.findByRole("checkbox", { name: /Operator notes/ }));
    await userEvent.click(screen.getByRole("checkbox", { name: /MAC addresses/ }));
    expect(screen.queryByRole("button", { name: "Download notes as CSV" })).not.toBeInTheDocument();
    for (const name of ["Download report", "Download JSON", "Download tunnels as CSV"]) {
      await waitFor(() => expect(screen.getByRole("button", { name })).toBeEnabled());
      await press(name);
    }
    const left = "?leave_out=notes&leave_out=mac";
    await waitFor(() => expect(asked).toEqual([`/report${left}`, `/export${left}`, `/export/tunnels.csv${left}`]));
    expect(writes).toEqual([]);
  });

  it("says so when it fails", async () => {
    server.use(http.get(`${API}/operations/op-1/report`, () => HttpResponse.json({ detail: "The database is away." }, { status: 503 })));
    open("report");
    await userEvent.click(await screen.findByRole("button", { name: "Download report" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("The database is away.");
    expect(screen.getByRole("button", { name: "Download report" })).toBeEnabled();
  });
});
