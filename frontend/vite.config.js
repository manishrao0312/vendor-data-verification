import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// Requests to /api are forwarded to the FastAPI backend on port 8000.
// 127.0.0.1, not localhost: Node 17+ may resolve localhost to IPv6 ::1, where uvicorn is not listening.
export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: { "/api": "http://127.0.0.1:8000" },
  },
});
