import { memo } from "react"
import type { ReactNode } from "react"

interface SectionProps {
  title: string
  more?: ReactNode
  children: ReactNode
}

const Section = memo(function Section({ title, more, children }: SectionProps) {
  return (
    <section className="mb-10">
      <div className="flex items-center justify-between mb-5">
        <h2 className="text-xl font-semibold tracking-[-0.01em]">{title}</h2>
        {more ? <span>{more}</span> : null}
      </div>
      {children}
    </section>
  )
})

export default Section