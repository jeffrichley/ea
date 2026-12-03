import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

// The PWA (ADR 0002): built into static files that the daemon serves.
export default defineConfig({
  plugins: [react()],
  test: {
    environment: "jsdom",
    setupFiles: ["./src/test/setup.ts"],
    // No mock leaks from one test into the next (handbook testing.md).
    restoreMocks: true,
  },
});
