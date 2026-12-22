import { fileURLToPath, URL } from "node:url";
import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

const api = process.env.YOURCAST_WEB_API ?? "http://localhost:8766";

export default defineConfig({
  // every path is relative to <base>, which the server writes for its address (app/web/server.py): one build
  // works on any domain and under any path
  base: "./",
  plugins: [
    react(),
    tailwindcss(),
    {
      name: "base-in-dev",
      apply: "serve",
      transformIndexHtml: (html) => html.replace("<!--head-->", '<base href="/"><title>Yourcast</title>'),
    },
  ],
  resolve: { alias: { "@": fileURLToPath(new URL("./src", import.meta.url)) } },
  // the API believes writes from its own origin only: in development that is the API's address
  server: { proxy: { "/api": { target: api, headers: { origin: api } } } },
  build: { outDir: "dist", emptyOutDir: true, target: "es2022", assetsInlineLimit: 0 },
});
