'use client'

import type { ReactNode } from 'react'
import TemplateShell from '@/components/layout/TemplateShell'
import { AdminGuard, AuthGuard } from '../auth-guards'

export default function AdminLayout({ children }: { children: ReactNode }) {
  return (
    <AuthGuard>
      <AdminGuard>
        <TemplateShell>{children}</TemplateShell>
      </AdminGuard>
    </AuthGuard>
  )
}
