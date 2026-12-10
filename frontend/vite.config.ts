import fs from "node:fs";
import path from "node:path";
import type { Plugin } from "vite";
import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";

const cesiumSource = "node_modules/cesium/Build/Cesium";
const cesiumBaseUrl = "cesiumStatic";

const MIME_MAP: Record<string, string> = {
  ".js": "application/javascript; charset=utf-8",
  ".json": "application/json; charset=utf-8",
  ".css": "text/css; charset=utf-8",
  ".png": "image/png",
  ".jpg": "image/jpeg",
  ".jpeg": "image/jpeg",
  ".svg": "image/svg+xml",
  ".wasm": "application/wasm",
  ".ktx2": "image/ktx2",
  ".glsl": "text/plain; charset=utf-8",
  ".woff": "font/woff",
  ".woff2": "font/woff2",
};

function serveCesiumStaticInDev(): Plugin {
  const cesiumAbsDir = path.resolve(import.meta.dirname, cesiumSource);
  const prefix = `/${cesiumBaseUrl}/`;
  return {
    name: "serve-cesium-static-dev",
    configureServer(server) {
      server.middlewares.use((req, res, next) => {
        const rawUrl = req.url?.split("?")[0] ?? "";
        if (!rawUrl.startsWith(prefix)) {
          next();
          return;
        }
        const relPath = rawUrl.slice(prefix.length);
        const absFile = path.resolve(cesiumAbsDir, relPath);
        if (!absFile.startsWith(cesiumAbsDir) || !fs.existsSync(absFile) || fs.statSync(absFile).isDirectory()) {
          res.statusCode = 404;
          res.end("Not Found");
          return;
        }
        const ext = path.extname(absFile).toLowerCase();
        res.setHeader("Content-Type", MIME_MAP[ext] ?? "application/octet-stream");
        fs.createReadStream(absFile).pipe(res);
      });
    },
  };
}

function copyCesiumStaticOnBuild(): Plugin {
  const cesiumAbsDir = path.resolve(import.meta.dirname, cesiumSource);
  return {
    name: "copy-cesium-static-flat",
    apply: "build",
    closeBundle() {
      const distCesiumDir = path.resolve(import.meta.dirname, "dist", cesiumBaseUrl);
      fs.mkdirSync(distCesiumDir, { recursive: true });
      for (const folder of ["ThirdParty", "Workers", "Assets", "Widgets"]) {
        const src = path.join(cesiumAbsDir, folder);
        const dest = path.join(distCesiumDir, folder);
        if (fs.existsSync(src)) {
          fs.cpSync(src, dest, { recursive: true, force: true });
        }
      }
    },
  };
}

export default defineConfig({
  plugins: [
    react(),
    tailwindcss(),
    serveCesiumStaticInDev(),
    copyCesiumStaticOnBuild(),
  ],
  define: {
    CESIUM_BASE_URL: JSON.stringify(`/${cesiumBaseUrl}`),
  },
  resolve: {
    alias: {
      "@": path.resolve(import.meta.dirname, "./src"),
    },
  },
  build: {
    chunkSizeWarningLimit: 3200,
    rolldownOptions: {
      output: {
        manualChunks(id) {
          if (id.includes("node_modules/cesium")) return "cesium-vendor";
          if (id.includes("node_modules/echarts")) return "echarts-vendor";
          if (id.includes("node_modules/react") || id.includes("node_modules/@tanstack")) {
            return "react-vendor";
          }
          return undefined;
        },
      },
    },
  },
  server: {
    port: 5173,
    proxy: {
      "/api": {
        target: "http://127.0.0.1:8000",
        changeOrigin: true,
      },
      "/health": {
        target: "http://127.0.0.1:8000",
        changeOrigin: true,
      },
    },
  },
});
