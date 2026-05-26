"use client"

import { Clapperboard, Film, LayoutDashboard, LogOut, Settings, Tv } from "lucide-react"

import { Link, useLocation } from "@/lib/react-router-compat"
import { useAuth } from "@/context/auth-context"

const navItems = [
  { path: "/", icon: LayoutDashboard, label: "首页" },
  { path: "/library/movie", icon: Film, label: "电影" },
  { path: "/library/tv", icon: Tv, label: "剧集" },
]

const adminItems = [{ path: "/settings", icon: Settings, label: "管理" }]

export default function Sidebar() {
  const location = useLocation()
  const { user, isAdmin, logout } = useAuth()

  const isActive = (path: string) => {
    if (path === "/") return location.pathname === "/"
    return location.pathname.startsWith(path)
  }

  const linkClass = (active: boolean) =>
    `flex items-center gap-3 px-3 py-2 rounded-[8px] text-[13px] font-medium transition-all duration-150 ${
      active
        ? "bg-[var(--accent-subtle)] text-[var(--accent)]"
        : "text-[var(--fg-tertiary)] hover:text-[var(--fg-secondary)] hover:bg-[var(--bg)]"
    }`

  return (
    <aside
      className="flex h-screen flex-col border-r border-[var(--border-light)]"
      style={{
        width: "var(--sidebar-w)",
        minWidth: "var(--sidebar-w)",
        background: "var(--sidebar-bg)",
      }}
    >
      <div className="flex h-[--header-h] flex-shrink-0 items-center gap-2.5 border-b border-[var(--border-light)] px-5">
        <Clapperboard className="h-6 w-6 text-[var(--accent)]" />
        <span className="text-[15px] font-semibold tracking-tight text-[var(--fg)]">影库</span>
      </div>

      <nav className="flex-1 space-y-0.5 overflow-y-auto px-3 py-5">
        <p className="mb-2 px-3 text-[10px] font-semibold uppercase tracking-[0.12em] text-[var(--fg-tertiary)]">浏览</p>
        {navItems.map(({ path, icon: Icon, label }) => (
          <Link key={path} to={path} className={linkClass(isActive(path))}>
            <Icon className="h-[18px] w-[18px] flex-shrink-0" />
            {label}
          </Link>
        ))}

        {isAdmin && (
          <>
            <p className="mb-2 mt-6 px-3 text-[10px] font-semibold uppercase tracking-[0.12em] text-[var(--fg-tertiary)]">管理</p>
            {adminItems.map(({ path, icon: Icon, label }) => (
              <Link key={path} to={path} className={linkClass(isActive(path))}>
                <Icon className="h-[18px] w-[18px] flex-shrink-0" />
                {label}
              </Link>
            ))}
          </>
        )}
      </nav>

      <div className="flex-shrink-0 border-t border-[var(--border-light)] px-3 py-3">
        <div className="flex items-center gap-3 px-2 py-1.5">
          <div className="flex h-8 w-8 flex-shrink-0 items-center justify-center rounded-full bg-[var(--accent-subtle)] text-xs font-bold text-[var(--accent)]">
            {user?.username?.charAt(0).toUpperCase() ?? "U"}
          </div>
          <div className="min-w-0 flex-1">
            <p className="truncate text-[13px] font-medium text-[var(--fg)]">{user?.username}</p>
            <p className="text-[11px] text-[var(--fg-tertiary)]">{isAdmin ? "管理员" : "用户"}</p>
          </div>
          <button
            onClick={logout}
            className="rounded-md p-1.5 text-[var(--fg-tertiary)] transition-colors hover:bg-red-400/10 hover:text-red-400"
            title="退出登录"
          >
            <LogOut className="h-4 w-4" />
          </button>
        </div>
      </div>
    </aside>
  )
}
