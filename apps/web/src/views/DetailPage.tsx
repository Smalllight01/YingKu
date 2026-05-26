"use client"

import { useEffect, useMemo, useState } from "react"
import Image from "next/image"
import { Clock, Heart, Loader2, Play, Star, UserRound } from "lucide-react"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { Link, useNavigate, useParams } from "@/lib/react-router-compat"
import { addFavorite, getMediaDetail, getMediaList, removeFavorite } from "@/api/endpoints"
import { formatRuntime, formatYear, posterUrl } from "@/types/media"
import type { CastMember, MediaFile, MediaItem } from "@/types/media"
import PosterCard from "@/components/ui/PosterCard"

function fileLabel(file: MediaFile) {
  if (file.episode_number) return `S${String(file.season_number ?? 1).padStart(2, "0")}E${String(file.episode_number).padStart(2, "0")}`
  return file.file_name || `文件 ${file.id}`
}

function seasonOf(file: MediaFile) {
  return file.season_number ?? 1
}

function episodeKey(file: MediaFile) {
  return file.episode_number ?? file.id
}

function episodeTitle(file: MediaFile) {
  const episode = file.episode_number
  const episodeEnd = file.episode_number_end
  if (episode) {
    return episodeEnd && episodeEnd !== episode ? `第 ${episode}-${episodeEnd} 集` : `第 ${episode} 集`
  }
  return file.file_name || `文件 ${file.id}`
}

function episodeDisplayName(file: MediaFile) {
  return file.episode_title?.trim() || file.file_name || fileLabel(file)
}

function groupSeasonEpisodes(files: MediaFile[], season: number) {
  const map = new Map<number, MediaFile[]>()
  files
    .filter((file) => seasonOf(file) === season)
    .forEach((file) => {
      const key = episodeKey(file)
      map.set(key, [...(map.get(key) || []), file])
    })

  return Array.from(map.entries())
    .sort(([a], [b]) => a - b)
    .map(([key, episodeFiles]) => ({
      key,
      files: episodeFiles.sort((a, b) => a.id - b.id),
      primary: episodeFiles[0],
    }))
}

export default function DetailPage() {
  const { id } = useParams<{ id: string }>()
  const navigate = useNavigate()
  const queryClient = useQueryClient()
  const mediaId = Number(id)
  const [versionModalOpen, setVersionModalOpen] = useState(false)
  const [pendingPlayFiles, setPendingPlayFiles] = useState<MediaFile[]>([])
  const [displaySeason, setDisplaySeason] = useState(1)
  const [faved, setFaved] = useState(false)

  const { data: item, isLoading } = useQuery({
    queryKey: ["media-detail", mediaId],
    queryFn: () => getMediaDetail(mediaId),
    enabled: !!mediaId,
  })
  const { data: related } = useQuery({
    queryKey: ["related-media", item?.library_id, item?.type],
    queryFn: () => getMediaList({ library_id: item?.library_id, type: item?.type, page_size: 12 }),
    enabled: !!item,
  })

  useEffect(() => {
    setFaved(Boolean(item?.is_favorite))
  }, [item?.is_favorite])

  const favoriteMutation = useMutation({
    mutationFn: (next: boolean) => next ? addFavorite(mediaId) : removeFavorite(mediaId),
    onMutate: (next) => {
      setFaved(next)
    },
    onError: () => {
      setFaved(Boolean(item?.is_favorite))
    },
    onSettled: () => {
      queryClient.invalidateQueries({ queryKey: ["media-detail", mediaId] })
      queryClient.invalidateQueries({ queryKey: ["favorite-media"] })
    },
  })

  const seasons = useMemo(() => {
    if (!item || item.type !== "tv" || !item.files?.length) return []
    return Array.from(new Set(item.files.map(seasonOf))).sort((a, b) => a - b)
  }, [item])

  useEffect(() => {
    if (seasons.length > 0 && !seasons.includes(displaySeason)) {
      setDisplaySeason(seasons[0])
    }
  }, [displaySeason, seasons])

  const displayEpisodes = useMemo(() => {
    if (!item || item.type !== "tv") return []
    return groupSeasonEpisodes(item.files || [], displaySeason)
  }, [displaySeason, item])

  if (isLoading) {
    return <div className="flex items-center justify-center py-20"><Loader2 className="h-8 w-8 animate-spin text-[var(--accent)]" /></div>
  }

  if (!item) {
    return (
      <section className="template-section">
        <div className="template-container empty-state">
          <h3>影片不存在</h3>
          <Link to="/">返回首页</Link>
        </div>
      </section>
    )
  }

  const genres = item.genres ? item.genres.split(",").map((g) => g.trim()).filter(Boolean) : []
  const hasFile = item.files && item.files.length > 0
  const cast = (item.cast_data || []) as CastMember[]

  const openVersionPicker = (files: MediaFile[]) => {
    if (files.length > 1) {
      setPendingPlayFiles(files)
      setVersionModalOpen(true)
      return
    }
    if (files[0]) navigate(`/player/${item.id}?fileId=${files[0].id}`)
  }

  const playPrimary = () => {
    if (!item.files?.length) return
    if (item.type === "tv") {
      const first = item.files[0]
      const sameEpisode = item.files.filter((file) =>
        (file.season_number ?? 1) === (first.season_number ?? 1) &&
        (file.episode_number ?? 0) === (first.episode_number ?? 0)
      )
      openVersionPicker(sameEpisode.length > 0 ? sameEpisode : [first])
      return
    }
    openVersionPicker(item.files)
  }

  const playResume = () => {
    if (item.progress?.file_id) navigate(`/player/${item.id}?fileId=${item.progress.file_id}`)
    else playPrimary()
  }

  return (
    <>
      <section className="detail-hero reveal">
        <div className="template-container">
          <div className="detail-poster">
            <div className="detail-poster-inner">
              {item.poster_path ? (
                <Image src={posterUrl(item.poster_path, "w500")} alt={item.title} fill sizes="300px" className="object-cover" priority />
              ) : (
                <div className="h-full w-full bg-[linear-gradient(145deg,#3457d5,#111827_62%,#000)]" />
              )}
            </div>
          </div>
          <div className="detail-info">
            <div className="detail-eyebrow"><span className="detail-eyebrow-dot" />{item.type === "tv" ? "剧集" : "电影"}</div>
            <h1 className="detail-title">{item.title}</h1>
            <div className="detail-meta">
              {item.vote_average > 0 && <span className="detail-rating"><Star fill="currentColor" />{item.vote_average.toFixed(1)}</span>}
              {formatYear(item.release_date) && <><span className="detail-meta-dot" /><span>{formatYear(item.release_date)}</span></>}
              {genres[0] && <><span className="detail-meta-dot" /><span>{genres.slice(0, 2).join(" / ")}</span></>}
              {formatRuntime(item.runtime) && <><span className="detail-meta-dot" /><span>{formatRuntime(item.runtime)}</span></>}
            </div>
            {item.overview && <p className="detail-desc">{item.overview}</p>}
            <div className="detail-actions">
              {hasFile && <button className="btn-pill" onClick={playPrimary}><Play fill="currentColor" />播放</button>}
              <button
                className={`fav-toggle${faved ? " faved" : ""}`}
                onClick={() => favoriteMutation.mutate(!faved)}
                disabled={favoriteMutation.isPending}
              >
                <Heart fill={faved ? "currentColor" : "none"} />{faved ? "已收藏" : "加入收藏"}
              </button>
              {item.progress && <button className="btn-pill btn-pill-secondary" onClick={playResume}><Clock />继续观看</button>}
            </div>
            <div className="detail-sidebar">
              {item.original_title && <div className="detail-field"><span className="detail-field-label">原名</span><span className="detail-field-value">{item.original_title}</span></div>}
              {genres.length > 0 && <div className="detail-field"><span className="detail-field-label">类型</span><span className="detail-field-value">{genres.join(" / ")}</span></div>}
              <div className="detail-field"><span className="detail-field-label">文件</span><span className="detail-field-value">{item.files?.length || 0} 个媒体文件</span></div>
              <div className="detail-field"><span className="detail-field-label">状态</span><span className="detail-field-value">{item.status === "scraped" ? "已刮削" : "待识别"}</span></div>
            </div>
          </div>
        </div>
      </section>

      {item.type === "tv" && seasons.length > 0 && (
        <section className="template-section section-alt reveal reveal-1">
          <div className="template-container">
            <div className="section-head">
              <h2>剧集</h2>
            </div>
            {seasons.length > 1 && (
              <div className="season-tabs">
                {seasons.map((season) => (
                  <button
                    key={season}
                    className={`season-tab${displaySeason === season ? " active" : ""}`}
                    onClick={() => setDisplaySeason(season)}
                  >
                    第 {season} 季
                  </button>
                ))}
              </div>
            )}
            <div className="episode-grid">
              {displayEpisodes.map((episode) => (
                <button
                  key={episode.key}
                  className="episode-card"
                  onClick={() => openVersionPicker(episode.files)}
                >
                  <div className="episode-card-num">{episodeTitle(episode.primary)}</div>
                  <div className="episode-card-title">{episodeDisplayName(episode.primary)}</div>
                  <div className="episode-card-dur">
                    {episode.primary.duration ? `${Math.round(episode.primary.duration / 60)} 分钟` : `${episode.files.length} 个版本`}
                  </div>
                </button>
              ))}
            </div>
          </div>
        </section>
      )}

      {cast.length > 0 && (
        <section className="template-section section-alt reveal reveal-1">
          <div className="template-container">
            <div className="section-head">
              <h2>演员与制作</h2>
              <Link to={`/library/all?q=${encodeURIComponent(cast[0].name)}`}>查看全部</Link>
            </div>
            <div className="cast-row">
              {cast.slice(0, 12).map((person) => (
                <button key={`${person.name}-${person.character}`} className="cast-card" onClick={() => navigate(`/library/all?q=${encodeURIComponent(person.name)}`)}>
                  <div className="cast-avatar">
                    {person.profile_path ? (
                      <Image src={`https://image.tmdb.org/t/p/w185${person.profile_path}`} alt={person.name} width={88} height={88} className="h-full w-full object-cover" loading="lazy" />
                    ) : (
                      <div className="cast-avatar-inner"><UserRound /></div>
                    )}
                  </div>
                  <div className="cast-name">{person.name}</div>
                  <div className="cast-role">{person.character}</div>
                </button>
              ))}
            </div>
          </div>
        </section>
      )}

      {related?.items && related.items.length > 1 && (
        <section className="template-section reveal reveal-2">
          <div className="template-container">
            <div className="section-head"><h2>相关推荐</h2></div>
            <div className="poster-grid">
              {related.items.filter((relatedItem: MediaItem) => relatedItem.id !== item.id).slice(0, 10).map((relatedItem: MediaItem) => <PosterCard key={relatedItem.id} item={relatedItem} showRuntime />)}
            </div>
          </div>
        </section>
      )}

      {versionModalOpen && (
        <div className="vm-overlay" onClick={(event) => event.target === event.currentTarget && setVersionModalOpen(false)}>
          <div className="vm-dialog">
            <h3>选择播放版本</h3>
            <p className="vm-sub">{item.title}</p>
            <div className="vm-list">
              {pendingPlayFiles.map((file) => (
                <button key={file.id} className="vm-item" onClick={() => { setVersionModalOpen(false); navigate(`/player/${item.id}?fileId=${file.id}`) }}>
                  <span className="vm-label">{file.file_name || fileLabel(file)}</span>
                  <span className="vm-fmt">{file.file_size ? `${(file.file_size / 1073741824).toFixed(1)} GB` : fileLabel(file)}</span>
                </button>
              ))}
            </div>
            <button className="vm-close" onClick={() => setVersionModalOpen(false)}>取消</button>
          </div>
        </div>
      )}
    </>
  )
}
