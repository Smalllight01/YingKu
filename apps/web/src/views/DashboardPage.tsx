"use client"

import { useCallback, useEffect, useMemo, useRef, useState } from "react"
import Image from "next/image"
import { ChevronLeft, ChevronRight, FolderPlus, Info, Loader2, Play, Sparkles, Star } from "lucide-react"
import { useQuery } from "@tanstack/react-query"
import { Link, useNavigate } from "@/lib/react-router-compat"
import { getContinueWatching, getMediaList, getRecentMedia } from "@/api/endpoints"
import { formatRuntime, formatYear, posterUrl } from "@/types/media"
import type { MediaItem } from "@/types/media"
import PosterCard from "@/components/ui/PosterCard"
import ContinueWatchingCard from "@/components/ui/ContinueWatchingCard"
import { useGlideCarousel } from "@/hooks/useGlideCarousel"
import { useAuth } from "@/context/auth-context"

function playerPath(item: MediaItem) {
  return `/player/${item.id}${item.progress?.file_id ? `?fileId=${item.progress.file_id}` : ""}`
}

function metaParts(item: MediaItem) {
  return [
    formatYear(item.release_date),
    item.genres?.split(",").map((part) => part.trim()).filter(Boolean).slice(0, 2).join(" / "),
    formatRuntime(item.runtime),
  ].filter(Boolean)
}

function progressTime(item: MediaItem) {
  return item.progress?.updated_at ? new Date(item.progress.updated_at).getTime() : 0
}

function sortByLatestProgress(items: MediaItem[]) {
  return [...items].sort((a, b) => progressTime(b) - progressTime(a))
}

export default function DashboardPage() {
  const navigate = useNavigate()
  const { isAdmin } = useAuth()
  const [heroIndex, setHeroIndex] = useState(0)
  const [heroFading, setHeroFading] = useState(false)
  const heroLockRef = useRef(false)
  const continueCarousel = useGlideCarousel({ itemSelector: ".cw-card", fallbackStep: 340 })

  const { data: continueList, isLoading: continueLoading } = useQuery({
    queryKey: ["continue-watching"],
    queryFn: getContinueWatching,
  })
  const { data: recentList } = useQuery({
    queryKey: ["recent-media"],
    queryFn: getRecentMedia,
  })
  const { data: topRated } = useQuery({
    queryKey: ["media-list", "all", "vote_average", 12],
    queryFn: () => getMediaList({ sort_by: "vote_average", page_size: 12 }),
  })

  const heroItems = useMemo(() => {
    const merged = [...(continueList || []), ...(recentList || []), ...(topRated?.items || [])]
    const seen = new Set<number>()
    return merged.filter((item) => {
      if (seen.has(item.id)) return false
      seen.add(item.id)
      return true
    }).slice(0, 5)
  }, [continueList, recentList, topRated?.items])

  const continueItems = useMemo(() => {
    if (continueList && continueList.length > 0) {
      return sortByLatestProgress(continueList)
    }

    const fallback = (recentList || []).filter((item) => {
      const progress = item.progress
      if (!progress || progress.is_finished) return false
      return progress.duration_seconds > 0 && progress.position_seconds > 0
    })

    return sortByLatestProgress(fallback)
  }, [continueList, recentList])

  const changeHero = (delta: number) => {
    if (heroItems.length <= 1 || heroLockRef.current) return

    heroLockRef.current = true
    setHeroFading(true)
    window.setTimeout(() => {
      setHeroIndex((value) => (value + delta + heroItems.length) % heroItems.length)
      setHeroFading(false)
      heroLockRef.current = false
    }, 500)
  }

  const goHero = (index: number) => {
    if (index === heroIndex || heroLockRef.current) return

    heroLockRef.current = true
    setHeroFading(true)
    window.setTimeout(() => {
      setHeroIndex(index)
      setHeroFading(false)
      heroLockRef.current = false
    }, 500)
  }

  useEffect(() => {
    if (heroItems.length <= 1) return
    const timer = window.setTimeout(() => changeHero(1), 5000)
    return () => window.clearTimeout(timer)
  }, [heroIndex, heroItems.length])

  useEffect(() => {
    continueCarousel.reset()
  }, [continueItems.length, continueCarousel.reset])

  const hero = heroItems[heroIndex]
  const isLoading = continueLoading && heroItems.length === 0
  const hasAnyMedia = heroItems.length > 0 || (recentList?.length || 0) > 0 || continueItems.length > 0

  return (
    <>
      {!isLoading && !hasAnyMedia && (
        <section className="hero hero-empty template-section reveal">
          <div className="template-container">
            <div className="empty-hero-poster" aria-hidden="true">
              <div className="empty-poster-stack one" />
              <div className="empty-poster-stack two" />
              <div className="empty-poster-main">
                <Sparkles />
                <span>YingKu</span>
              </div>
            </div>

            <div className="hero-content empty-hero-content">
              <div className="hero-text-group">
                <div className="hero-eyebrow">
                  <span className="hero-eyebrow-dot" /> 准备开始
                </div>
                <h1 className="hero-title">把你的影视库带进来</h1>
                <p className="hero-desc">
                  添加一个本地或 WebDAV 媒体库，扫描完成后，这里会显示最近添加、继续观看和推荐内容。
                </p>
              </div>

              <div className="hero-actions">
                {isAdmin ? (
                  <Link to="/settings?tab=media" className="btn-pill">
                    <FolderPlus />
                    添加媒体库
                  </Link>
                ) : (
                  <Link to="/library/all" className="btn-pill">
                    <Play fill="currentColor" />
                    浏览媒体库
                  </Link>
                )}
                <Link to="/settings" className="btn-pill btn-pill-secondary">
                  <Info />
                  管理设置
                </Link>
              </div>

              <div className="empty-hero-steps">
                <span>1 添加媒体库</span>
                <span>2 扫描文件</span>
                <span>3 开始播放</span>
              </div>
            </div>
          </div>
        </section>
      )}

      {hero && (
        <section className="hero template-section reveal">
          <button className="hero-carousel-arrow prev" onClick={() => changeHero(-1)} aria-label="上一部">
            <ChevronLeft />
          </button>
          <button className="hero-carousel-arrow next" onClick={() => changeHero(1)} aria-label="下一部">
            <ChevronRight />
          </button>

          <div className="template-container">
            <div className={`hero-poster-wrap${heroFading ? " fade-out" : ""}`}>
              <div className="hero-poster-inner">
                {hero.poster_path ? (
                  <div className="hero-poster-art">
                    <Image
                      src={posterUrl(hero.poster_path, "w500")}
                      alt={hero.title}
                      fill
                      sizes="340px"
                      className="object-cover"
                      priority
                    />
                  </div>
                ) : (
                  <div className="hero-poster-art bg-[linear-gradient(145deg,#3457d5,#111827_62%,#000)]" />
                )}
              </div>
            </div>

            <div className="hero-content">
              <div className={`hero-text-group${heroFading ? " fade-out" : ""}`}>
                <div className="hero-eyebrow">
                  <span className="hero-eyebrow-dot" /> 本周热映
                </div>
                <h1 className="hero-title">{hero.title}</h1>
                <div className="hero-meta">
                  {hero.vote_average > 0 && (
                    <span className="hero-rating">
                      <Star fill="currentColor" />
                      {hero.vote_average.toFixed(1)}
                    </span>
                  )}
                  {metaParts(hero).map((part) => (
                    <span key={part} className="contents">
                      <span className="hero-meta-dot" />
                      <span>{part}</span>
                    </span>
                  ))}
                </div>
                {hero.overview && <p className="hero-desc">{hero.overview}</p>}
              </div>

              <div className="hero-actions">
                <button className="btn-pill" onClick={() => navigate(playerPath(hero))}>
                  <Play fill="currentColor" />
                  播放
                </button>
                <Link to={`/detail/${hero.id}`} className="btn-pill btn-pill-secondary">
                  <Info />
                  详细信息
                </Link>
              </div>

              <div className="hero-dots">
                {heroItems.map((item, index) => (
                  <button
                    key={item.id}
                    className={`hero-dot${index === heroIndex ? " active" : ""}`}
                    onClick={() => goHero(index)}
                    aria-label={`第 ${index + 1} 部`}
                  />
                ))}
              </div>
            </div>
          </div>
        </section>
      )}

      {isLoading && (
        <div className="flex items-center justify-center py-20">
          <Loader2 className="h-8 w-8 animate-spin text-[var(--accent)]" />
        </div>
      )}

      <section className="template-section section-alt reveal reveal-1">
        <div className="template-container">
          <div className="section-head">
            <h2>继续观看</h2>
          </div>

          {continueLoading ? (
            <div className="scroll-row continue-row">
              {Array.from({ length: 3 }).map((_, index) => (
                <div key={index} className="cw-card cw-skeleton" aria-hidden="true">
                  <div className="cw-thumb" />
                  <div className="cw-meta">
                    <div className="skeleton-line wide" />
                    <div className="skeleton-line" />
                  </div>
                </div>
              ))}
            </div>
          ) : continueItems.length > 0 ? (
            <div className="continue-carousel">
              <div
                ref={continueCarousel.viewportRef}
                className="continue-viewport"
                {...continueCarousel.viewportHandlers}
              >
                <div
                  ref={continueCarousel.trackRef}
                  className={`scroll-row continue-row carousel-track${continueCarousel.isDragging ? " is-dragging" : ""}`}
                  style={continueCarousel.trackStyle}
                >
                  {continueItems.slice(0, 12).map((item) => (
                    <ContinueWatchingCard key={`${item.id}-${item.progress?.file_id || "default"}`} item={item} />
                  ))}
                </div>
              </div>
            </div>
          ) : (
            <div className={`continue-empty${!hasAnyMedia ? " onboarding" : ""}`}>
              <span>暂无播放进度</span>
              <Link to={isAdmin && !hasAnyMedia ? "/settings?tab=media" : "/library/all"}>
                {isAdmin && !hasAnyMedia ? "添加媒体库" : "去媒体库看看"}
              </Link>
            </div>
          )}
        </div>
      </section>

      <section className="template-section reveal reveal-2">
        <div className="template-container">
          <div className="section-head">
            <h2>最近添加</h2>
            {recentList && recentList.length > 0 && <Link to="/library/all">查看全部</Link>}
          </div>
          {recentList && recentList.length > 0 ? (
            <div className="poster-grid">
              {recentList.slice(0, 12).map((item) => (
                <PosterCard key={item.id} item={item} showRuntime />
              ))}
            </div>
          ) : (
            <div className="home-empty-grid" aria-label="暂无最近添加内容">
              {Array.from({ length: 6 }).map((_, index) => (
                <div key={index} className="empty-poster-tile">
                  <span />
                </div>
              ))}
            </div>
          )}
        </div>
      </section>
    </>
  )
}
