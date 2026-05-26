import { create } from "zustand"

type Theme = "dark" | "light"

function getInitialTheme(): Theme {
  if (typeof window === "undefined") return "light"
  return (localStorage.getItem("yingku-theme-v8") as Theme) || (localStorage.getItem("yingku-theme-v7") as Theme) || "light"
}

function applyTheme(theme: Theme) {
  if (typeof window === "undefined") return
  const root = document.documentElement
  root.dataset.theme = theme === "dark" ? "dark" : "light"
  root.classList.toggle("light", theme === "light")
  localStorage.setItem("yingku-theme-v8", theme)
}

interface ThemeState {
  theme: Theme
  toggle: () => void
}

export const useThemeStore = create<ThemeState>((set, get) => {
  const initial = getInitialTheme()
  applyTheme(initial)

  return {
    theme: initial,
    toggle: () => {
      const next = get().theme === "dark" ? "light" : "dark"
      applyTheme(next)
      set({ theme: next })
    },
  }
})
