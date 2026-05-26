'use client'

import NextLink from 'next/link'
import {
  useParams as useNextParams,
  usePathname,
  useRouter,
  useSearchParams as useNextSearchParams,
} from 'next/navigation'
import { useCallback, useEffect, type AnchorHTMLAttributes, type ReactNode } from 'react'

type NavigateOptions = { replace?: boolean }
export type NavigateFunction = {
  (to: string, options?: NavigateOptions): void
  (delta: number): void
}

type LinkProps = Omit<AnchorHTMLAttributes<HTMLAnchorElement>, 'href'> & {
  to: string
  replace?: boolean
  prefetch?: boolean
  children?: ReactNode
}

export function Link({ to, replace, prefetch, children, ...props }: LinkProps) {
  return (
    <NextLink href={to} replace={replace} prefetch={prefetch} {...props}>
      {children}
    </NextLink>
  )
}

export function useNavigate(): NavigateFunction {
  const router = useRouter()
  return ((to: string | number, options?: NavigateOptions) => {
    if (typeof to === 'number') {
      if (to < 0) router.back()
      else router.forward()
      return
    }
    if (options?.replace) router.replace(to)
    else router.push(to)
  }) as NavigateFunction
}

export function useLocation() {
  const pathname = usePathname()
  const searchParams = useNextSearchParams()
  const search = searchParams.toString()
  return {
    pathname,
    search: search ? `?${search}` : '',
  }
}

export function useParams<T extends Record<string, string | undefined> = Record<string, string | undefined>>() {
  return useNextParams() as T
}

export function useSearchParams(): [URLSearchParams, (next: Record<string, string>, options?: NavigateOptions) => void] {
  const router = useRouter()
  const pathname = usePathname()
  const params = useNextSearchParams()
  const currentSearch = params.toString()
  const writable = new URLSearchParams(currentSearch)
  const setParams = useCallback((next: Record<string, string>, options?: NavigateOptions) => {
    const query = new URLSearchParams(next).toString()
    if (query === currentSearch) return
    const target = query ? `${pathname}?${query}` : pathname
    if (options?.replace) router.replace(target)
    else router.push(target)
  }, [currentSearch, pathname, router])
  return [writable, setParams]
}

export function Navigate({ to, replace }: { to: string; replace?: boolean }) {
  const router = useRouter()
  useEffect(() => {
    if (replace) router.replace(to)
    else router.push(to)
  }, [replace, router, to])
  return null
}

export function BrowserRouter({ children }: { children: ReactNode }) {
  return <>{children}</>
}

export function Routes({ children }: { children: ReactNode }) {
  return <>{children}</>
}

export function Route() {
  return null
}

export function Outlet() {
  return null
}
