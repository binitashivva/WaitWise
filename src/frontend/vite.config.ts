import { defineConfig } from "vitest/config";
import react from "@vitejs/plugin-react";

// The backend serves the built app under /app/*, so dev and "normal use" use the same paths.
const BACKEND = "http://127.0.0.1:8000";

export default defineConfig({
  base: "/app/",
  plugins: [react()],
  server: {
    proxy: {
      "/auth": BACKEND,
      "/doctors": BACKEND,
      "/queues": BACKEND,
      "/predictions": BACKEND,
      "/visits": BACKEND,
      "/admin": BACKEND,
      // Anchored so this never also matches /patient/*, which is a backend page, not this API.
      "^/p/": BACKEND,
    },
  },
  build: {
    outDir: "dist",
    emptyOutDir: true,
  },
  test: {
    environment: "jsdom",
    environmentOptions: { jsdom: { url: "http://localhost/app/" } }, // matches the router's basename
    setupFiles: ["./src/test/setup.ts"],
    exclude: ["**/node_modules/**", "**/e2e/**"],
    pool: "forks", // the threads pool intermittently loses its runner context here
  },
});
