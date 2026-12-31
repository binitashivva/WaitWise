import { defineConfig } from "vitest/config";
import react from "@vitejs/plugin-react";

// The backend serves the built app under /app/*, so dev and "normal use" use the same paths.
const BACKEND = "http://127.0.0.1:8000";

/** The built app serves patient.html at /patient/{code}; this does the same in `npm run dev`. */
const patientPageInDev = {
  name: "patient-page-in-dev",
  configureServer(server: { middlewares: { use: (handler: DevHandler) => void } }) {
    server.middlewares.use((request, _response, next) => {
      if (request.url?.startsWith("/patient/")) request.url = "/app/patient.html";
      next();
    });
  },
};
type DevHandler = (request: { url?: string }, response: unknown, next: () => void) => void;

export default defineConfig({
  base: "/app/",
  plugins: [react(), patientPageInDev],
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
    // Two separate pages: the patient page imports nothing from the staff app.
    rolldownOptions: { input: { main: "index.html", patient: "patient.html" } },
  },
  test: {
    environment: "jsdom",
    environmentOptions: { jsdom: { url: "http://localhost/app/" } }, // matches the router's basename
    setupFiles: ["./src/test/setup.ts"],
    exclude: ["**/node_modules/**", "**/e2e/**"],
    pool: "forks", // the threads pool intermittently loses its runner context here
  },
});
