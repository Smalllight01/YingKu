"use client"

import { memo } from "react"
import Image from "next/image"
import { Play, Star } from "lucide-react"
import { Link } from "@/lib/react-router-compat"
import { backdropUrl, formatRuntime, formatYear, posterUrl } from "@/types/media"
import type { MediaItem } from "@/types/media"

interface PosterCardProps {
  item: MediaItem
  aspect?: "poster" | "backdrop"
  showProgress?: boolean
  progress?: number
  showRuntime?: boolean
}

function subText(item: MediaItem, showRuntime?: boolean) {
  const fallbackType = item.type === "tv" ? "剧集" : "电影"
  return [
    formatYear(item.release_date),
    showRuntime ? formatRuntime(item.runtime) : item.genres?.split(",")[0]?.trim() || fallbackType,
  ].filter(Boolean)
}

const PosterCard = memo(function PosterCard({ item, aspect = "poster", showProgress, progress, showRuntime }: PosterCardProps) {
  const isBackdrop = aspect === "backdrop"
  const hasImage = isBackdrop ? !!item.backdrop_path : !!item.poster_path
  const title = item.display_title || item.first_file_name || item.title
  const parts = subText(item, showRuntime)

  return (
    <Link to={`/detail/${item.id}`} className="poster-card">
      <div className={`poster-img${isBackdrop ? " backdrop" : ""}`}>
        {hasImage ? (
          <Image
            src={isBackdrop ? backdropUrl(item.backdrop_path!) : posterUrl(item.poster_path!)}
            alt={title}
            fill
            sizes={isBackdrop ? "(max-width: 768px) 280px, 380px" : "(max-width: 768px) 136px, 190px"}
            className="poster-art object-cover"
            loading="lazy"
          />
        ) : (
          <div className="poster-art flex h-full w-full items-end bg-[linear-gradient(145deg,#3457d5,#111827_62%,#000)] p-3">
            <span className="line-clamp-4 text-sm font-medium leading-tight text-white">{title}</span>
          </div>
        )}
        {item.vote_average > 0 && (
          <span className="poster-rating">
            <Star fill="currentColor" />
            {item.vote_average.toFixed(1)}
          </span>
        )}
        {showProgress && progress !== undefined && progress > 0 && (
          <div className="absolute inset-x-0 bottom-0 h-[3px] bg-white/20">
            <div className="h-full bg-[var(--accent)]" style={{ width: `${Math.min(progress, 100)}%` }} />
          </div>
        )}
        <div className="poster-hover">
          <div className="poster-mini-play">
            <Play fill="currentColor" />
          </div>
        </div>
      </div>
      <div className="poster-info">
        <div className="poster-title">{title}</div>
        <div className="poster-sub">
          <span>{parts[0] || (item.status === "pending" ? "待识别" : "未知年份")}</span>
          {parts[1] && <span className="poster-sub-dot" />}
          {parts[1] && <span>{parts[1]}</span>}
        </div>
      </div>
    </Link>
  )
})

export default PosterCard
