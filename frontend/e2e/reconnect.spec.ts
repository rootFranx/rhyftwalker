import { createServer, connect, type Server, type Socket } from "node:net";
import { API, expect, test, visit } from "./lab";

// The browser reaches the backend through here, so the connection can really be cut.
const PORT = 19_080;
const backend = new URL(API);
test.use({
  launchOptions: {
    args: [`--host-resolver-rules=${(process.env.E2E_HOST_RULES ?? "").replace(/MAP 127\.0\.0\.1:18080 [^,]+/, `MAP 127.0.0.1:18080 127.0.0.1:${PORT}`)}`],
  },
});

class Wire {
  private server: Server | null = null;
  private sockets = new Set<Socket>();

  open() {
    this.server = createServer((client) => {
      const upstream = connect(Number(backend.port), backend.hostname);
      for (const [socket, other] of [[client, upstream], [upstream, client]]) {
        this.sockets.add(socket);
        socket.pipe(other);
        socket.on("error", () => other.destroy());
        socket.on("close", () => (this.sockets.delete(socket), other.destroy()));
      }
    });
    return new Promise<void>((ready) => this.server!.listen(PORT, "127.0.0.1", ready));
  }

  cut() {
    this.server?.close();
    this.sockets.forEach((socket) => socket.destroy());
  }
}

test("a page that lost the connection says so, and catches up when it is back", async ({ page, lab, request, errors }) => {
  const wire = new Wire();
  await wire.open();
  try {
    const asked: string[] = [];
    page.on("request", (r) => r.url().includes("/events/stream") && r.method() === "GET" && asked.push(r.url()));
    await visit(page, lab, "events");
    const status = page.getByRole("status", { name: "Live updates" });
    await expect(status).toHaveText("Live");
    const add = async (hostname: string) =>
      expect((await request.post(`${API}/hosts`, { data: { operation_id: lab.op, hostname } })).ok()).toBe(true);
    await add("before-01");
    await expect(page.getByText("Host before-01 recorded")).toBeVisible();

    for (const round of [1, 2]) {
      wire.cut();
      await expect(status).toHaveText("Offline");
      await page.screenshot({ path: `test-results/shots/not-live-${round}.png` });
      for (const n of [1, 2, 3]) await add(`missed-${round}${n}`);
      await expect(page.getByText(/Host missed-/)).toHaveCount((round - 1) * 3);
      await wire.open();
      await expect(status).toHaveText("Live", { timeout: 20_000 });
      for (const n of [1, 2, 3]) await expect(page.getByText(`Host missed-${round}${n} recorded`)).toHaveCount(1);
      expect(asked.at(-1)).toMatch(/after=\d+/);
    }
  } finally {
    wire.cut();
  }
  errors.length = 0; // each request that found nobody
});
