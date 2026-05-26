'use client'

import type { ReactNode } from 'react'
import Layout from '@/components/layout/Layout'
import { AuthGuard } from '../auth-guards'

export default function ProtectedLayout({ children }: { children: ReactNode }) {
  return (
    <AuthGuard>
      <Layout>{children}</Layout>
    </AuthGuard>
  )
}
