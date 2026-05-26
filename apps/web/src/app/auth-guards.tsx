'use client'

import { useEffect, type ReactNode } from 'react'
import { useRouter } from 'next/navigation'
import { Loader2 } from 'lucide-react'
import { useAuth } from '@/context/auth-context'

function LoadingScreen() {
  return (
    <div className="flex h-screen items-center justify-center bg-[var(--bg)]">
      <Loader2 className="h-8 w-8 animate-spin text-[var(--accent)]" />
    </div>
  )
}

export function AuthGuard({ children }: { children: ReactNode }) {
  const router = useRouter()
  const { isAuthenticated, isLoading } = useAuth()

  useEffect(() => {
    if (!isLoading && !isAuthenticated) router.replace('/login')
  }, [isAuthenticated, isLoading, router])

  if (isLoading || !isAuthenticated) return <LoadingScreen />
  return <>{children}</>
}

export function AdminGuard({ children }: { children: ReactNode }) {
  const router = useRouter()
  const { isAdmin, isLoading } = useAuth()

  useEffect(() => {
    if (!isLoading && !isAdmin) router.replace('/')
  }, [isAdmin, isLoading, router])

  if (isLoading || !isAdmin) return <LoadingScreen />
  return <>{children}</>
}
