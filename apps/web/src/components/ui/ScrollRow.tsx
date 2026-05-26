"use client"

import { useRef, useState, useEffect } from "react"
import { ChevronLeft, ChevronRight, Loader2 } from "lucide-react"
import { Link } from "@/lib/react-router-compat"
import type { MediaItem } from "@/types/media"
import PosterCard from "./PosterCard"

interface ScrollRowProps {
  title: string
  items: MediaItem[]
  isLoading?: boolean
  viewAllLink?: string
  showProgress?: boolean
}

export default function ScrollRow({ title, items, isLoading, viewAllLink, showProgress }: ScrollRowProps) {
  const scrollRef = useRef<HTMLDivElement>(null)
  const [canScrollLeft, setCanScrollLeft] = useState(false)
  const [canScrollRight, setCanScrollRight] = useState(true)

  const updateScrollButtons = () => {
    const el = scrollRef.current
    if (!el) return
    setCanScrollLeft(el.scrollLeft > 0)
    setCanScrollRight(el.scrollLeft + el.clientWidth < el.scrollWidth - 10)
  }

  useEffect(() => {
    const el = scrollRef.current
    if (el) {
      el.addEventListener("scroll", updateScrollButtons, { passive: true })
      updateScrollButtons()
      return () => el.removeEventListener("scroll", updateScrollButtons)
    }
  }, [items])

  const scroll = (direction: "left" | "right") => {
    scrollRef.current?.scrollBy({ left: direction === "left" ? -600 : 600, behavior: "smooth" })
  }

  if (isLoading) {
    return (
      <div className="pt-8">
        <h3 className="text-xl font-semibold tracking-[-0.01em] mb-5">{title}</h3>
        <div className="flex items-center justify-center py-12"><Loader2 className="h-6 w-6 animate-spin text-[var(--accent)]" /></div>
      </div>
    )
  }
  if (items.length === 0) return null

  return (
    <div className="pt-8">
      <div className="flex items-baseline justify-between mb-5">
        <h3 className="text-xl font-semibold tracking-[-0.01em]">{title}</h3>
        {viewAllLink && <Link to={viewAllLink} className="text-[13px] text-[var(--fg-tertiary)] hover:text-[var(--fg-secondary)] transition-colors">查看全部</Link>}
      </div>
      <div className="group/row relative -mx-2">
        {canScrollLeft && (
          <button onClick={() => scroll("left")} className="absolute left-0 top-0 z-10 flex h-full w-12 items-center justify-center bg-gradient-to-r from-[var(--bg)] to-transparent opacity-0 group-hover/row:opacity-100 transition-opacity">
            <ChevronLeft className="h-8 w-8 text-[var(--fg)]" />
          </button>
        )}
        <div ref={scrollRef} className="flex gap-4 overflow-x-auto overflow-y-clip px-2 py-3 -my-3 scrollbar-hide scroll-smooth snap-x">
          {items.map((item) => (
            <div key={item.id} className={`flex-shrink-0 snap-start ${item.type === "tv" ? "w-[280px]" : "w-[180px]"}`}>
              <PosterCard item={item} aspect={item.type === "tv" ? "backdrop" : "poster"} showProgress={showProgress}
                progress={showProgress ? ((item.progress?.position_seconds ?? 0) / (item.progress?.duration_seconds ?? 1)) * 100 : undefined} />
            </div>
          ))}
        </div>
        {canScrollRight && (
          <button onClick={() => scroll("right")} className="absolute right-0 top-0 z-10 flex h-full w-12 items-center justify-center bg-gradient-to-l from-[var(--bg)] to-transparent opacity-0 group-hover/row:opacity-100 transition-opacity">
            <ChevronRight className="h-8 w-8 text-[var(--fg)]" />
          </button>
        )}
      </div>
    </div>
  )
}