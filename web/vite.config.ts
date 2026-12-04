import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

export default defineConfig({
  plugins: [react()],
  server: {
    host: "localhost",
    port: 5193,
    strictPort: true,
    proxy: {
      "/api": process.env.VITE_API_PROXY || "http://127.0.0.1:8300",
      "/health": process.env.VITE_API_PROXY || "http://127.0.0.1:8300",
    },
  },
});
