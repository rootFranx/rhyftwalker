import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

export default defineConfig({
  plugins: [react()],
  // Not localhost, for the reason given in src/api/client.ts.
  server: { host: "127.0.0.1", port: 5173, strictPort: true },
  build: {
    // three.js is ~1.3 MB on its own; it is lazy-loaded with the 3D canvas.
    chunkSizeWarningLimit: 1500,
  },
  test: {
    environment: "jsdom",
    include: ["src/**/*.test.{ts,tsx}"],
    setupFiles: ["./src/test/setup.ts"],
    restoreMocks: true,
  },
});
