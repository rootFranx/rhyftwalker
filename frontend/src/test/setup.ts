import "@testing-library/jest-dom/vitest";
import { configure } from "@testing-library/react";
import { cleanup } from "@testing-library/react";
import { afterAll, afterEach, beforeAll, beforeEach, vi } from "vitest";
import { setSession } from "../api/session";
import { resetLab, server } from "./server";

// jsdom has no canvas, so the 2D renderer is replaced by one button per element.
// Real rendering and hit-testing are covered by the Playwright suite.
vi.mock("../render/GraphCanvas2D", () => import("./CanvasStub"));

// jsdom implements <dialog> without its modal methods.
HTMLDialogElement.prototype.showModal = function () {
  this.open = true;
};
HTMLDialogElement.prototype.close = function () {
  this.open = false;
  this.dispatchEvent(new Event("close"));
};
HTMLCanvasElement.prototype.getContext = () => null;

beforeEach(() => setSession("test-session"));
beforeAll(() => server.listen({ onUnhandledRequest: "error" }));
afterEach(() => {
  cleanup();
  localStorage.clear();
  server.resetHandlers();
  resetLab();
});
afterAll(() => server.close());

// The first test to open a page also waits for its code to load.
configure({ asyncUtilTimeout: 4_000 });
