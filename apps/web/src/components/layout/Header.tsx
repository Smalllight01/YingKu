import { Link, useLocation, useNavigate } from '@/lib/react-router-compat'
import { useState } from 'react'
import { useAuth } from '@/context/auth-context'
import { useThemeStore } from '@/stores/themeStore'
import { Sun, Moon, Menu, X, ChevronLeft, Settings } from 'lucide-react'

export default function Header() {
  const location = useLocation()
  const navigate = useNavigate()
  const { user, isAdmin, logout } = useAuth()
  const [drawerOpen, setDrawerOpen] = useState(false)
  const { theme, toggle: toggleTheme } = useThemeStore()

  const isHome = location.pathname === '/'

  const closeDrawer = () => setDrawerOpen(false)

  const navItems = [
    { path: '/', label: '首页' },
    { path: '/library/movie', label: '媒体库' },
  ]

  const isActive = (path: string) => {
    if (path === '/') return location.pathname === '/'
    return location.pathname.startsWith(path)
  }

  const navBg = theme === 'dark'
    ? 'oklch(12% 0.014 260 / var(--glass-alpha-heavy))'
    : 'oklch(97% 0.004 85 / 0.82)'

  return (
    <>
      {/* ── Glass Top Nav ── */}
      <nav
        className="fixed top-0 left-0 right-0 z-[100] flex items-center gap-3 px-4 sm:gap-4 sm:px-6 lg:gap-7 lg:px-[var(--content-padding)]"
        style={{
          height: 'var(--nav-h)',
          background: navBg,
          backdropFilter: 'saturate(var(--glass-saturate)) blur(var(--glass-blur-nav))',
          WebkitBackdropFilter: 'saturate(var(--glass-saturate)) blur(var(--glass-blur-nav))',
          borderBottom: '1px solid var(--glass-border)',
          boxShadow: '0 1px 0 oklch(100% 0 0 / 0.04), 0 16px 42px oklch(0% 0 0 / 0.28)',
        }}
      >
        {/* Hamburger (mobile < lg) */}
        <button
          className="lg:hidden flex w-10 h-10 rounded-full items-center justify-center text-fg-secondary flex-shrink-0"
          onClick={() => setDrawerOpen(!drawerOpen)}
          aria-label="菜单"
        >
          {drawerOpen ? <X size={20} /> : <Menu size={20} />}
        </button>

        {/* Back button (non-home pages on mobile) */}
        {!isHome && (
          <button
            onClick={() => navigate(-1)}
            className="hidden sm:flex lg:hidden items-center gap-1 px-3 py-2 rounded-full text-sm font-medium text-fg-secondary hover:text-fg hover:bg-white/5 transition-all"
          >
            <ChevronLeft size={16} />
            返回
          </button>
        )}

        {/* Brand */}
        <Link to="/" className="text-lg sm:text-xl font-semibold tracking-normal text-fg whitespace-nowrap select-none flex-shrink-0">
          影库
        </Link>

        {/* Desktop Nav Links (lg+) */}
        <div className="hidden lg:flex gap-1.5">
          {navItems.map(({ path, label }) => (
            <Link key={path} to={path} className={`nav-link ${isActive(path) ? 'active' : ''}`}>
              {label}
            </Link>
          ))}
        </div>

        {/* Right */}
        <div className="ml-auto flex items-center gap-1 sm:gap-2.5 flex-shrink-0">
          {/* Theme toggle */}
          <button
            onClick={toggleTheme}
            className="w-9 h-9 rounded-md flex items-center justify-center text-fg-secondary hover:text-fg hover:bg-white/5 transition-all"
            aria-label="切换主题"
          >
            {theme === 'dark' ? <Sun size={18} /> : <Moon size={18} />}
          </button>

          {/* Settings (desktop) */}
          {isAdmin && (
            <Link to="/settings" className="hidden sm:flex w-9 h-9 rounded-md items-center justify-center text-fg-secondary hover:text-fg hover:bg-white/5 transition-all" aria-label="设置">
              <Settings size={18} />
            </Link>
          )}

          {/* Avatar */}
          <button
            onClick={() => { logout(); navigate('/login') }}
            className="w-9 h-9 rounded-md flex items-center justify-center text-base font-semibold text-white flex-shrink-0 hover:shadow-[var(--shadow-accent)] transition-all"
            style={{ background: 'linear-gradient(135deg, var(--accent), oklch(58% 0.12 28))' }}
            title="退出登录"
          >
            {user?.username?.charAt(0).toUpperCase() ?? 'U'}
          </button>
        </div>
      </nav>

      {/* ── Mobile Drawer Overlay ── */}
      <div
        className={`fixed inset-0 z-[98] bg-black/50 backdrop-blur-sm transition-opacity duration-300 lg:hidden ${drawerOpen ? 'opacity-100 pointer-events-auto' : 'opacity-0 pointer-events-none'}`}
        onClick={closeDrawer}
      />

      {/* ── Mobile Drawer ── */}
      <div
        className={`fixed top-[var(--nav-h)] left-0 bottom-0 z-[99] w-[280px] max-w-[85vw] flex flex-col gap-1 p-4 transition-transform duration-300 lg:hidden ${
          drawerOpen ? 'translate-x-0' : '-translate-x-full'
        }`}
        style={{
          background: `oklch(14% 0.004 85 / 0.8)`,
          backdropFilter: 'saturate(var(--glass-saturate)) blur(var(--glass-blur-nav))',
          WebkitBackdropFilter: 'saturate(var(--glass-saturate)) blur(var(--glass-blur-nav))',
          borderRight: '2px solid var(--glass-border)',
        }}
      >
        {navItems.map(({ path, label }) => (
          <Link
            key={path}
            to={path}
            onClick={closeDrawer}
            className={`flex items-center gap-4 px-4 py-3.5 rounded-md text-base font-medium transition-all ${
              isActive(path) ? 'text-fg bg-white/10' : 'text-fg-secondary hover:text-fg hover:bg-white/5'
            }`}
          >
            {label}
          </Link>
        ))}
        <div className="h-px bg-[var(--border)] my-1" />
        <Link
          to="/settings"
          onClick={closeDrawer}
          className="flex items-center gap-4 px-4 py-3.5 rounded-md text-base font-medium text-fg-secondary hover:text-fg hover:bg-white/5 transition-all"
        >
          设置
        </Link>
        <button
          onClick={() => { logout(); navigate('/login') }}
          className="flex items-center gap-4 px-4 py-3.5 rounded-md text-base font-medium text-fg-secondary hover:text-fg hover:bg-white/5 transition-all text-left"
        >
          退出登录
        </button>
      </div>
    </>
  )
}
