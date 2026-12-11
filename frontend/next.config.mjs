function apiProxyTarget() {
  const raw =
    process.env.API_INTERNAL_URL ||
    process.env.NEXT_PUBLIC_API_URL ||
    'http://localhost:8000/api/v1';
  return raw.replace(/\/$/, '');
}

// Content-Security-Policy is built per request in proxy.ts (lib/csp.ts): scripts need a fresh nonce.

/** @type {import('next').NextConfig} */
const nextConfig = {
  output: 'standalone',
  // Do not advertise the framework (security audit O8, web side).
  poweredByHeader: false,
  // The app never uses next/image. Keep the image optimizer off: its endpoint carries
  // unauthenticated RCE/DoS advisories on Next 14 (blocked again in proxy.ts).
  images: { unoptimized: true },
  // Cloud/remote VMs often miss native FS events; poll so Fast Refresh sees edits.
  webpack: (config, { dev }) => {
    if (dev) {
      config.watchOptions = {
        ...(config.watchOptions || {}),
        poll: 1000,
        aggregateTimeout: 300,
      };
    }
    return config;
  },
  // Same baseline as the API. Public booking/ordering/shop pages stay embeddable on a shop's own website.
  async headers() {
    const base = [
      { key: 'X-Content-Type-Options', value: 'nosniff' },
      { key: 'Referrer-Policy', value: 'strict-origin-when-cross-origin' },
      { key: 'Strict-Transport-Security', value: 'max-age=31536000; includeSubDomains' },
      { key: 'Permissions-Policy', value: 'camera=(self), microphone=(), geolocation=(self)' },
    ];
    return [
      { source: '/:path*', headers: base },
      // Self-hosted fonts and brand art change only when the build does: cache hard in the browser/CDN.
      { source: '/fonts/:path*', headers: [{ key: 'Cache-Control', value: 'public, max-age=31536000, immutable' }] },
      { source: '/brand/:path*', headers: [{ key: 'Cache-Control', value: 'public, max-age=86400, stale-while-revalidate=604800' }] },
      { source: '/((?!book|order|stay|storefront|shop).*)', headers: [{ key: 'X-Frame-Options', value: 'DENY' }] },
    ];
  },
  async redirects() {
    return [{ source: '/login', destination: '/', permanent: false }];
  },
  async rewrites() {
    return [
      {
        source: '/api/v1/:path*',
        destination: `${apiProxyTarget()}/:path*`,
      },
    ];
  },
};

export default nextConfig;
