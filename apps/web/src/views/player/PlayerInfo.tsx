import { useEffect, useMemo, useState } from 'react'
import Image from 'next/image'
import type { NavigateFunction } from '@/lib/react-router-compat'
import { Star } from 'lucide-react'
import type { PlayUrlFile } from '@/api/endpoints'
import type { MediaFile, MediaItem, MediaItemDetail } from '@/types/media'
import { backdropUrl, formatRuntime, formatYear } from '@/types/media'
import { useGlideCarousel } from '@/hooks/useGlideCarousel'
import { cn } from './utils'

type PlayerInfoProps = {
  item: MediaItemDetail | undefined
  currentFile: PlayUrlFile | undefined
  needsTranscode: boolean
  selectorFiles: MediaFile[]
  relatedItems: MediaItem[]
  navigate: NavigateFunction
}

function episodeLabel(file: MediaFile) {
  const ep = file.episode_number ?? 1
  const epEnd = file.episode_number_end
  return epEnd && epEnd !== ep ? `第 ${ep}-${epEnd} 集` : `第 ${ep} 集`
}

function episodeDisplayName(file: MediaFile) {
  return file.episode_title?.trim() || file.file_name || episodeLabel(file)
}

function sameEpisode(a: MediaFile | undefined, b: MediaFile | PlayUrlFile | undefined) {
  if (!a || !b) return false
  return (a.season_number ?? 1) === (b.season_number ?? 1)
    && (a.episode_number ?? 0) === (b.episode_number ?? 0)
}

function relatedMeta(item: MediaItem) {
  return formatYear(item.release_date) || (item.type === 'tv' ? '剧集' : '电影')
}

export function PlayerInfo({ item, currentFile, needsTranscode, selectorFiles, relatedItems, navigate }: PlayerInfoProps) {
  const genres = item?.genres ? item.genres.split(',').map((genre) => genre.trim()).filter(Boolean) : []
  const playbackModeLabel = currentFile?.transcode_mode === 'audio'
    ? '音频转码'
    : currentFile?.transcode_mode === 'video'
      ? '视频转码'
      : '直连播放'

  const curFile = selectorFiles.find((file) => file.id === currentFile?.file_id)
  const playingSeason = curFile ? (curFile.season_number ?? 1) : 1
  const [displaySeason, setDisplaySeason] = useState(playingSeason)
  const episodeCarousel = useGlideCarousel({ itemSelector: '.ep-card', fallbackStep: 276 })
  const relatedCarousel = useGlideCarousel({ itemSelector: '.rel-card', fallbackStep: 220 })

  useEffect(() => {
    setDisplaySeason(playingSeason)
  }, [playingSeason])

  const seasons = useMemo(() => {
    if (!item || item.type !== 'tv' || !selectorFiles.length) return []
    const set = new Set<number>()
    selectorFiles.forEach((file) => set.add(file.season_number ?? 1))
    return Array.from(set).sort((a, b) => a - b)
  }, [item, selectorFiles])

  const displayEpisodes = useMemo(() => {
    if (!item || item.type !== 'tv' || !selectorFiles.length) return []
    const seen = new Set<number>()
    return selectorFiles
      .filter((file) => (file.season_number ?? 1) === displaySeason)
      .filter((file) => {
        const episode = file.episode_number ?? file.id
        if (seen.has(episode)) return false
        seen.add(episode)
        return true
      })
      .sort((a, b) => (a.episode_number ?? 1) - (b.episode_number ?? 1))
  }, [displaySeason, item, selectorFiles])

  const currentEpisodeIndex = useMemo(() => {
    if (!currentFile) return -1
    return displayEpisodes.findIndex((file) => sameEpisode(file, currentFile))
  }, [currentFile, displayEpisodes])

  useEffect(() => {
    episodeCarousel.reset()
  }, [displaySeason, displayEpisodes.length, episodeCarousel.reset])

  useEffect(() => {
    if (currentEpisodeIndex >= 0) {
      episodeCarousel.scrollToIndex(Math.max(0, currentEpisodeIndex - 1))
    }
  }, [currentEpisodeIndex, displaySeason, episodeCarousel.scrollToIndex])

  useEffect(() => {
    relatedCarousel.reset()
  }, [relatedItems.length, relatedCarousel.reset])

  if (!item) return null

  return (
    <>
      <section className="sec">
        <h1 className="info-title">{item.title}</h1>
        <div className="info-meta">
          {item.vote_average > 0 && <span className="inline-flex items-center gap-1 text-[var(--warn)]"><Star fill="currentColor" className="h-3.5 w-3.5" />{item.vote_average.toFixed(1)}</span>}
          {formatYear(item.release_date) && <><span className="sep" />{formatYear(item.release_date)}</>}
          {genres[0] && <><span className="sep" />{genres.slice(0, 2).join(' / ')}</>}
          {formatRuntime(item.runtime) && <><span className="sep" />{formatRuntime(item.runtime)}</>}
          {currentFile?.resolution && <><span className="sep" />{currentFile.resolution}</>}
          {currentFile && <><span className="sep" /><span className={cn(needsTranscode ? 'text-[var(--warn)]' : 'text-[var(--success)]')}>{playbackModeLabel}</span></>}
        </div>
        {item.overview && <p className="info-desc">{item.overview}</p>}
        {genres.length > 0 && (
          <div className="info-tags">
            {genres.map((genre) => <span key={genre} className="info-tag">{genre}</span>)}
          </div>
        )}
      </section>

      {item.type === 'tv' && seasons.length > 0 && (
        <section className="sec player-episodes-sec">
          <h2 className="sec-head">剧集</h2>
          {seasons.length > 1 && (
            <div className="season-tabs player-season-tabs">
              {seasons.map((season) => (
                <button
                  key={season}
                  className={`season-tab${displaySeason === season ? ' active' : ''}`}
                  onClick={() => setDisplaySeason(season)}
                >
                  第 {season} 季
                </button>
              ))}
            </div>
          )}
          <div className="player-carousel player-episode-carousel">
            <div
              ref={episodeCarousel.viewportRef}
              className="player-carousel-viewport"
              {...episodeCarousel.viewportHandlers}
            >
              <div
                ref={episodeCarousel.trackRef}
                className={`ep-row-h carousel-track${episodeCarousel.isDragging ? ' is-dragging' : ''}`}
                style={episodeCarousel.trackStyle}
              >
                {displayEpisodes.map((file) => {
                  const isCurrent = sameEpisode(file, currentFile)
                  return (
                    <button key={file.id} className={`ep-card${isCurrent ? ' active' : ''}`} onClick={() => navigate(`?fileId=${file.id}`, { replace: true })}>
                      <div className="ep-card-num">{episodeLabel(file)}</div>
                      <div className="ep-card-title">{episodeDisplayName(file)}</div>
                      {file.duration && <div className="ep-card-dur">{Math.round(file.duration / 60)} 分钟</div>}
                    </button>
                  )
                })}
              </div>
            </div>
          </div>
        </section>
      )}
      {relatedItems.length > 0 && (
        <section className="sec">
          <h2 className="sec-head">相关推荐</h2>
          <div className="player-carousel">
            <div
              ref={relatedCarousel.viewportRef}
              className="player-carousel-viewport"
              {...relatedCarousel.viewportHandlers}
            >
              <div
                ref={relatedCarousel.trackRef}
                className={`rel-row carousel-track${relatedCarousel.isDragging ? ' is-dragging' : ''}`}
                style={relatedCarousel.trackStyle}
              >
                {relatedItems.slice(0, 12).map((related) => (
                  <button key={related.id} className="rel-card" onClick={() => navigate(`/detail/${related.id}`)}>
                    <div className="rel-poster">
                      {related.backdrop_path ? (
                        <Image src={backdropUrl(related.backdrop_path)} alt={related.title} fill sizes="200px" className="object-cover" />
                      ) : (
                        <div className="h-full w-full bg-[linear-gradient(135deg,#3a1a1a,#1a1a2a)]" />
                      )}
                    </div>
                    <div className="rel-name">{related.title}</div>
                    <div className="rel-meta">{relatedMeta(related)}</div>
                  </button>
                ))}
              </div>
            </div>
          </div>
        </section>
      )}
    </>
  )
}
