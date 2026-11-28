import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  output: "standalone",
  // pg is a plain node dependency; keep it out of the bundle
  serverExternalPackages: ["pg"],
  turbopack: {
    rules: {
      "*.css": {
        loaders: ["@tailwindcss/turbopack"],
        as: "*.css",
      },
    },
  },
};

export default nextConfig;
