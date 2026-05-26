"use client"

import type { ReactNode } from "react"
import { useEffect, useState } from "react"
import { LogOut, Menu, Moon, Sun, X } from "lucide-react"
import { Link, useLocation, useNavigate } from "@/lib/react-router-compat"
import { useAuth } from "@/context/auth-context"
import { useThemeStore } from "@/stores/themeStore"

const navItems = [
  { path: "/", label: "首页" },
  { path: "/library/all", label: "媒体库" },
  { path: "/favorites", label: "收藏" },
]

function activeFor(pathname: string, path: string) {
  if (path === "/") return pathname === "/"
  if (path === "/library/all") return pathname.startsWith("/library")
  return pathname.startsWith(path)
}

export function TemplateNav() {
  const location = useLocation()
  const navigate = useNavigate()
  const { isAdmin, logout } = useAuth()
  const { theme, toggle } = useThemeStore()
  const [open, setOpen] = useState(false)

  const close = () => setOpen(false)
  const signOut = () => {
    close()
    logout()
    navigate("/login")
  }

  useEffect(() => {
    document.body.classList.toggle("mobile-menu-lock", open)
    return () => document.body.classList.remove("mobile-menu-lock")
  }, [open])

  return (
    <>
      <header className="nav">
        <div className="nav-inner">
          <Link to="/" className="nav-brand" onClick={close}>
            影库<span className="nav-brand-sub">YingKu</span>
          </Link>
          <nav aria-label="主导航">
            <ul className="nav-links">
              {navItems.map((item) => (
                <li key={item.path}>
                  <Link to={item.path} className={activeFor(location.pathname, item.path) ? "active" : ""}>
                    {item.label}
                  </Link>
                </li>
              ))}
              {isAdmin && (
                <li>
                  <Link to="/settings" className={location.pathname.startsWith("/settings") ? "active" : ""}>
                    管理
                  </Link>
                </li>
              )}
            </ul>
          </nav>
          <div className="nav-actions">
            <button className="nav-btn" onClick={toggle} title="切换主题" aria-label="切换主题">
              {theme === "dark" ? <Sun /> : <Moon />}
            </button>
            <button className="nav-btn" onClick={signOut} title="退出登录" aria-label="退出登录">
              <LogOut />
            </button>
            <button className="nav-btn nav-hamburger" onClick={() => setOpen((value) => !value)} title="菜单" aria-label="菜单">
              {open ? <X /> : <Menu />}
            </button>
          </div>
        </div>
      </header>
      <div className={`mobile-menu${open ? " open" : ""}`}>
        {navItems.map((item) => (
          <Link key={item.path} to={item.path} onClick={close} className={activeFor(location.pathname, item.path) ? "active" : ""}>
            {item.label}
          </Link>
        ))}
        {isAdmin && <Link to="/settings" onClick={close} className={location.pathname.startsWith("/settings") ? "active" : ""}>管理</Link>}
        <button onClick={signOut}>退出登录</button>
      </div>
    </>
  )
}

export default function TemplateShell({ children }: { children: ReactNode }) {
  return (
    <>
      <TemplateNav />
      <main>{children}</main>
    </>
  )
}
