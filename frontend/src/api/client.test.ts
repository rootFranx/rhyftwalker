import { http, HttpResponse } from "msw";
import { describe, expect, it } from "vitest";
import { API, server } from "../test/server";
import { request } from "./client";

describe("request", () => {
  it("repeats list parameters and drops undefined ones", async () => {
    let query = "";
    server.use(
      http.get(`${API}/x`, ({ request: received }) => {
        query = new URL(received.url).search;
        return HttpResponse.json({});
      }),
    );
    await request("/x", { params: { id: ["a", "b"], n: 5, skip: undefined } });
    expect(query).toBe("?id=a&id=b&n=5");
  });

  it("turns field errors into readable text", async () => {
    const detail = [{ loc: ["body", "ip_address"], msg: "Value error, not an address" }];
    server.use(http.get(`${API}/x`, () => HttpResponse.json({ detail }, { status: 422 })));
    await expect(request("/x")).rejects.toMatchObject({ status: 422, message: "ip address: not an address" });
  });

  it("says when the backend cannot be reached", async () => {
    server.use(http.get(`${API}/x`, () => HttpResponse.error()));
    await expect(request("/x")).rejects.toMatchObject({ status: null, message: expect.stringContaining("Could not reach") });
  });
});
