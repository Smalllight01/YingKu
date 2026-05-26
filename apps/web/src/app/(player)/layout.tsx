'use client'

import type { ReactNode } from 'react'
import { AuthGuard } from '../auth-guards'

export default function PlayerLayout({ children }: { children: ReactNode }) {
  return <AuthGuard>{children}</AuthGuard>
}
