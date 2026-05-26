import type { Config } from "tailwindcss"
import animate from "tailwindcss-animate"

const config: Config = {
  darkMode: ["class"],
  content: ["./src/**/*.{js,ts,jsx,tsx,mdx}"],
  theme: {
    extend: {
      colors: {
        bg: "var(--bg)",
        "bg-raised": "var(--bg-raised)",
        "bg-overlay": "var(--bg-overlay)",
        "sidebar-bg": "var(--sidebar-bg)",
        fg: "var(--fg)",
        "fg-secondary": "var(--fg-secondary)",
        "fg-tertiary": "var(--fg-tertiary)",
        accent: "var(--accent)",
        "accent-subtle": "var(--accent-subtle)",
        "accent-hover": "var(--accent-hover)",
        border: "var(--border)",
        "border-light": "var(--border-light)",
        "border-focus": "var(--border-focus)",
        surface: "var(--bg-raised)",
        "surface-hover": "var(--accent-subtle)",
        background: "hsl(var(--background))",
        foreground: "hsl(var(--foreground))",
        card: { DEFAULT: "hsl(var(--card))", foreground: "hsl(var(--card-foreground))" },
        popover: { DEFAULT: "hsl(var(--popover))", foreground: "hsl(var(--popover-foreground))" },
        primary: { DEFAULT: "hsl(var(--primary))", foreground: "hsl(var(--primary-foreground))" },
        secondary: { DEFAULT: "hsl(var(--secondary))", foreground: "hsl(var(--secondary-foreground))" },
        muted: { DEFAULT: "hsl(var(--muted))", foreground: "hsl(var(--muted-foreground))" },
        destructive: { DEFAULT: "hsl(var(--destructive))", foreground: "hsl(var(--destructive-foreground))" },
        ring: "hsl(var(--ring))",
        input: "hsl(var(--input))",
      },
      borderRadius: {
        sm: "var(--radius-sm)",
        md: "var(--radius-md)",
        lg: "var(--radius-lg)",
        xl: "var(--radius-xl)",
      },
      boxShadow: {
        xs: "var(--shadow-xs)",
        sm: "var(--shadow-sm)",
        md: "var(--shadow-md)",
        lg: "var(--shadow-lg)",
        xl: "var(--shadow-xl)",
        "inner-highlight": "var(--inner-highlight)",
        card: "var(--shadow-sm), var(--inner-highlight)",
        "card-hover": "var(--shadow-md), var(--inner-highlight)",
      },
      transitionTimingFunction: {
        "ease-out": "var(--ease-out)",
        "ease-spring": "var(--ease-spring)",
      },
      width: { sidebar: "var(--sidebar-w)" },
      height: { header: "var(--header-h)" },
    },
  },
  plugins: [animate],
}

export default config