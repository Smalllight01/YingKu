import type { NextConfig } from 'next'

const backend = process.env.BACKEND_URL || 'http://localhost:8000'

const proxyRoutes = [
  '/Users',
  '/Items',
  '/Videos',
  '/System',
  '/Shows',
  '/Sessions',
  '/UserViews',
  '/UserItems',
  '/UserPlayedItems',
  '/UserFavoriteItems',
  '/MediaSegments',
  '/Episode',
  '/emby',
]

const nextConfig: NextConfig = {
  allowedDevOrigins: ['192.168.1.102', '192.168.1.102:3000'],
  images: {
    localPatterns: [
      {
        pathname: '/posters/**',
      },
    ],
    remotePatterns: [
      {
        protocol: 'https',
        hostname: 'image.tmdb.org',
        pathname: '/t/p/**',
      },
    ],
  },
  turbopack: {
    root: process.cwd(),
  },
  async rewrites() {
    return [
      { source: '/api/:path*', destination: `${backend}/api/:path*` },
      { source: '/posters/:path*', destination: `${backend}/posters/:path*` },
      ...proxyRoutes.map((route) => ({
        source: `${route}/:path*`,
        destination: `${backend}${route}/:path*`,
      })),
    ]
  },
}

export default nextConfig
