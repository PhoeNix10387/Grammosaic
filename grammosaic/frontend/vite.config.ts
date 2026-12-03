import { defineConfig, loadEnv } from "vite";
import react from "@vitejs/plugin-react";
export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, ".", "GRAMMOSAIC_");
  const proxy = {
    "/api": {
      target: env.GRAMMOSAIC_API_TARGET || "http://127.0.0.1:9019",
      changeOrigin: false,
    },
  };
  return {
    plugins: [react(), {
      name: "reader-retry-modules",
      transformIndexHtml: {
        order: "post",
        handler(_html, { bundle }) {
          if (!bundle) return;
          const entries = Object.values(bundle).flatMap(chunk =>
            chunk.type === "chunk" && chunk.isDynamicEntry ? [[chunk.name, chunk.fileName]] : []);
          // Keep retries pinned to the build that supplied this document.
          return [{ tag: "meta", attrs: { name: "reader-modules", content: JSON.stringify(Object.fromEntries(entries)) } }];
        },
      },
    }],
    server: { host: "127.0.0.1", port: 5187, proxy },
    preview: { host: "127.0.0.1", port: 5187, proxy },
  };
});
