/** @type {import('next').NextConfig} */
const nextConfig = {
  async rewrites() {
    const internalApiBaseUrl = process.env.INTERNAL_API_BASE_URL || "http://backend:8000";
    return [
      {
        source: "/api/backend/:path*",
        destination: `${internalApiBaseUrl}/api/v1/:path*`,
      },
    ];
  },
};

module.exports = nextConfig;
