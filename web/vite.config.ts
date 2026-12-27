import { defineConfig } from "vite";

export default defineConfig({
  build: { outDir: "../backend/service/static", emptyOutDir: true, chunkSizeWarningLimit: 900 },
});
