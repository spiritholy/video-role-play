import { fileURLToPath } from "node:url";
import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// dev server 的 /api 代理目标端口，与 run.py 的默认端口保持一致（VRP_PORT 可覆盖）。
// 后端若因端口占用自动避让到了别的端口，dev 模式下需显式 VRP_PORT=<端口> pnpm dev。
const backendPort = process.env.VRP_PORT || "8770";

// 两个独立入口：任务页（index.html）与声纹库页（voiceprints.html）。
// 后端用 StaticFiles 直接服务 dist，不设 SPA fallback，所以多页构建而非客户端路由。
const entry = (name: string) => fileURLToPath(new URL(name, import.meta.url));

export default defineConfig({
  plugins: [react()],
  build: {
    rollupOptions: {
      input: {
        main: entry("index.html"),
        voiceprints: entry("voiceprints.html"),
      },
    },
  },
  server: {
    proxy: {
      "/api": `http://127.0.0.1:${backendPort}`,
    },
  },
});
