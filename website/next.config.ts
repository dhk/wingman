import type { NextConfig } from "next";

// Vercel builds with `next build`; vinext (vite.config.ts) builds for Cloudflare.
const nextConfig: NextConfig = {
  typescript: { tsconfigPath: "tsconfig.next.json" },
  webpack(config) {
    // Vite reads `?raw` imports natively; webpack needs to be told.
    config.module.rules.push({ resourceQuery: /raw/, type: "asset/source" });
    return config;
  },
};

export default nextConfig;
