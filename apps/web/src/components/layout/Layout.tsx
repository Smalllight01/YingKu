import type { ReactNode } from "react"
import TemplateShell from "./TemplateShell"

export default function Layout({ children }: { children: ReactNode }) {
  return <TemplateShell>{children}</TemplateShell>
}
