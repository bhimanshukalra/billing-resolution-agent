import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

export default defineConfig({
  plugins: [react()],
  // While developing, the Python server answers the API calls.
  server: { proxy: { "/api": "http://127.0.0.1:8000" } },
});
