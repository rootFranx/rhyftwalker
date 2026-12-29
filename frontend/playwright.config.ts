import { defineConfig } from "@playwright/test";
import { signedIn } from "./e2e/session";

const hostRules = process.env.E2E_HOST_RULES;
const network = hostRules ? [`--host-resolver-rules=${hostRules}`] : [];
/** WebGL without a graphics card. */
const software = [...network, "--use-angle=swiftshader", "--enable-unsafe-swiftshader"];

export default defineConfig({
  testDir: "./e2e",
  timeout: 60_000,
  expect: { timeout: 10_000 },
  forbidOnly: true,
  fullyParallel: true,
  workers: 4,
  reporter: "list",
  use: {
    actionTimeout: 10_000,
    baseURL: "http://127.0.0.1:4173",
    storageState: signedIn,
    viewport: { width: 1440, height: 900 },
    screenshot: "only-on-failure",
  },
  projects: [
    {
      name: "webgl",
      testIgnore: /no-webgl|hostile|large/,
      use: { launchOptions: { args: software } },
    },
    {
      // Recent Chromium refuses some requests to this machine by itself. Other
      // browsers do not, so that is off here and only our own defences count.
      name: "hostile",
      testMatch: /hostile/,
      use: { launchOptions: { args: [...network, "--disable-features=LocalNetworkAccessChecks,BlockInsecurePrivateNetworkRequests,PrivateNetworkAccessSendPreflights"] } },
    },
    {
      // A browser that really has no WebGL, rather than a mocked check.
      name: "no-webgl",
      testMatch: /no-webgl/,
      use: { launchOptions: { args: [...network, "--disable-3d-apis"] } },
    },
    {
      // Drawing 2,000 hosts without a graphics card takes most of the processor, which
      // delays whatever runs beside it. So these start once all others are done, one at a time.
      name: "large-topology",
      testMatch: /large/,
      dependencies: ["webgl", "hostile", "no-webgl"],
      workers: 1,
      use: { launchOptions: { args: software } },
    },
  ],
});
