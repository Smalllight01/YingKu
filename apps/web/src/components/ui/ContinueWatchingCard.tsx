"use client"

import { memo } from "react"
import Image from "next/image"
import { Play } from "lucide-react"
import { useNavigate } from "@/lib/react-router-compat"
import { backdropUrl, posterUrl } from "@/types/media"
import type { MediaItem } from "@/types/media"

function playerPath(item: MediaItem) {
  return `/player/${item.id}${item.progress?.file_id ? `?fileId=${item.progress.file_id}` : ""}`
}

const ContinueWatchingCard = memo(function ContinueWatchingCard({ item }: { item: MediaItem }) {
  const navigate = useNavigate()
  const progress = item.progress
  const progressPercent = progress && progress.duration_seconds > 0
    ? Math.min(100, Math.max(0, Math.round((progress.position_seconds / progress.duration_seconds) * 100)))
    : 0

  return (
    <button className="cw-card text-left" onClick={() => navigate(playerPath(item))} title={item.title}>
      <div className="cw-thumb">
        {item.backdrop_path ? (
          <Image
            src={backdropUrl(item.backdrop_path, "w780")}
            alt={item.title}
            fill
            sizes="320px"
            className="cw-thumb-art object-cover"
            loading="lazy"
          />
        ) : item.poster_path ? (
          <Image
            src={posterUrl(item.poster_path, "w500")}
            alt={item.title}
            fill
            sizes="320px"
            className="cw-thumb-art object-cover"
            loading="lazy"
          />
        ) : (
          <div className="cw-thumb-art bg-[linear-gradient(145deg,#3457d5,#111827_62%,#000)]" />
        )}

        <span className="cw-play-btn">
          <Play fill="currentColor" />
        </span>

        {progressPercent > 0 && (
          <div className="cw-progress">
            <div className="cw-progress-fill" style={{ width: `${progressPercent}%` }} />
          </div>
        )}
      </div>

      <div className="cw-meta">
        <div className="cw-title">{item.title}</div>
        <div className="cw-sub">{progressPercent > 0 ? `已看 ${progressPercent}%` : "继续播放"}</div>
      </div>
    </button>
  )
})

export default ContinueWatchingCard
