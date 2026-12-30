import type { NextConfig } from "next";

// The Content-Security-Policy is set per request with a fresh nonce in src/proxy.ts
// (ADR-0011). These headers don't change between requests, so they live here.
const securityHeaders = [
  { key: "X-Content-Type-Options", value: "nosniff" },
  { key: "Referrer-Policy", value: "strict-origin-when-cross-origin" },
  { key: "X-Frame-Options", value: "DENY" },
  // A browser that came over HTTPS once never tries plain HTTP again. It ignores this on http://localhost (RFC 6797).
  { key: "Strict-Transport-Security", value: "max-age=31536000" },
  // The soil page takes a photo through the file picker; nothing else needs a device sensor.
  { key: "Permissions-Policy", value: "camera=(self), microphone=(), geolocation=(), payment=(), usb=()" },
  { key: "Cross-Origin-Opener-Policy", value: "same-origin" },
];

const nextConfig: NextConfig = {
  // A self-contained server in .next/standalone, so the Docker image needs no node_modules (ADR-0005).
  output: "standalone",
  poweredByHeader: false,
  // No page uses next/image, so its server part stays off: no /_next/image address, and no sharp in the image (45 MB,
  // a native picture decoder, partly LGPL). Next copies sharp into the standalone server even when this is off.
  images: { unoptimized: true },
  outputFileTracingExcludes: {
    "*": ["sharp", "@img", "@emnapi", "detect-libc"].map((name) => `node_modules/${name}/**`),
  },
  // Only for the licence check (scripts/notices.mjs), never in the image.
  productionBrowserSourceMaps: process.env.BROWSER_SOURCE_MAPS === "1",
  async headers() {
    return [{ source: "/:path*", headers: securityHeaders }];
  },
};

export default nextConfig;
