import { defineConfig, loadEnv } from "vite";
import react from "@vitejs/plugin-react";
export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, ".", "GRAMMOSAIC_");
  const proxy = { "/api": env.GRAMMOSAIC_API_TARGET || "http://127.0.0.1:9019" };
  return {
    plugins: [react()],
    server: { host: "127.0.0.1", port: 5187, proxy },
    preview: { host: "127.0.0.1", port: 5187, proxy },
  };
});
