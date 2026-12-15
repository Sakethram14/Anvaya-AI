import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

const apiTarget = process.env.VITE_API_TARGET || "http://127.0.0.1:8000";

const proxyConfig = {
  "/api": {
    target: apiTarget,
    changeOrigin: true,
  },
  "/health": {
    target: apiTarget,
    changeOrigin: true,
  },
  "/version": {
    target: apiTarget,
    changeOrigin: true,
  },
  // FastAPI's interactive API reference, linked from the footer
  "/docs": {
    target: apiTarget,
    changeOrigin: true,
  },
  "/openapi.json": {
    target: apiTarget,
    changeOrigin: true,
  },
};

export default defineConfig({
  plugins: [react()],
  server: {
    host: "127.0.0.1",
    port: 5173,
    proxy: proxyConfig,
  },
  preview: {
    host: "127.0.0.1",
    port: 5173,
    proxy: proxyConfig,
  },
});
