import { dirname } from "node:path";
import { fileURLToPath } from "node:url";

const appRoot = dirname(fileURLToPath(import.meta.url));

/** @type {import('next').NextConfig} */
const nextConfig = {
  // Self-contained server bundle for the Docker image (apps/web/Dockerfile).
  output: "standalone",
  devIndicators: false,
  allowedDevOrigins: ["127.0.0.1"],
  experimental: {
    // The authenticated import proxy applies its own 50 MB bound. Allow the
    // middleware to forward these requests intact to that validation boundary.
    proxyClientMaxBodySize: "52mb",
  },
  turbopack: {
    root: appRoot,
  },
  // Dashboard reads the HealthSave Observatory v2 API. Server components fetch API_BASE
  // directly; this rewrite lets any client-side fetch hit same-origin /api/*.
  async rewrites() {
    const api = process.env.API_BASE ?? "http://localhost:8000";
    // Dynamic local route handlers (including reviewed document imports) must
    // run before the generic backend proxy, just like static local handlers.
    return { fallback: [{ source: "/api/:path*", destination: `${api}/api/:path*` }] };
  },
};

export default nextConfig;
