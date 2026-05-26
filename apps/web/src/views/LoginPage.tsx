"use client"

import { useState } from "react"
import { useNavigate } from "@/lib/react-router-compat"
import { useAuth } from "@/context/auth-context"
import { useThemeStore } from "@/stores/themeStore"
import { Clapperboard, LogIn, Moon, Sun } from "lucide-react"

export default function LoginPage() {
  const navigate = useNavigate()
  const { login, isLoading } = useAuth()
  const [username, setUsername] = useState("admin")
  const [password, setPassword] = useState("")
  const [error, setError] = useState("")
  const { theme, toggle: toggleTheme } = useThemeStore()

  const handleLogin = async (event: React.FormEvent) => {
    event.preventDefault()
    setError("")
    if (!username.trim()) { setError("请输入用户名"); return }
    if (!password.trim()) { setError("请输入密码"); return }
    try {
      await login(username.trim(), password)
      navigate("/")
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "登录失败")
    }
  }

  return (
    <div className="login-page">
      <button onClick={toggleTheme} className="nav-btn login-theme" title="切换主题" aria-label="切换主题">
        {theme === "dark" ? <Sun /> : <Moon />}
      </button>

      <div className="login-brand">
        <Clapperboard />
        <h1>影库</h1>
        <p>私人媒体中心</p>
      </div>

      <form onSubmit={handleLogin} className="settings-card login-card">
        <div className="settings-card-header">登录</div>
        <div className="login-fields">
          <label>
            <span>账号</span>
            <input
              type="text"
              value={username}
              onChange={(event) => setUsername(event.target.value)}
              placeholder="输入用户名"
              autoComplete="username"
              className="settings-input"
            />
          </label>
          <label>
            <span>密码</span>
            <input
              type="password"
              value={password}
              onChange={(event) => setPassword(event.target.value)}
              placeholder="输入密码"
              autoComplete="current-password"
              className="settings-input"
            />
          </label>
          {error && <p className="login-error">{error}</p>}
          <button type="submit" disabled={isLoading} className="btn-pill login-submit">
            {isLoading ? <span className="inline-block h-4 w-4 animate-spin rounded-full border-2 border-white border-t-transparent" /> : <LogIn />}
            登录
          </button>
        </div>
      </form>
    </div>
  )
}
