// Vite builds the React app and serves it while you develop.
// /api is forwarded to the FastAPI service and /auth to Keycloak, like nginx does in Docker.
import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

export default defineConfig({
  plugins: [react()],
  server: {
    port: 3000,
    proxy: {
      "/api": { target: "http://localhost:8000", rewrite: (p) => p.replace(/^\/api/, "") },
      "/auth": { target: "http://localhost:8081", xfwd: true },
    },
  },
  test: { environment: "jsdom", setupFiles: ["src/setupTests.ts"] },
});
