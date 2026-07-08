import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    watch: {
      // Docker Desktop on Windows doesn't reliably forward native fs events
      // across the bind mount, so fall back to polling for HMR.
      usePolling: true,
      interval: 300,
    },
  },
});
