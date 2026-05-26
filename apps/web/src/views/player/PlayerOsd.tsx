import React, { useRef, useState } from 'react'
import { Captions, Check, Maximize, Monitor, Pause, Play, Search, Upload, Volume2, VolumeX } from 'lucide-react'
import type { PlayerSourceFile, PlayerSubtitleMenuState } from './types'
import { QUALITIES, subtitleDisplayName } from './utils'

type PlaybackState = {
  paused: boolean
  currentTime: number
  duration: number
  bufferedPercent: number
  volume: number
  muted: boolean
  playbackRate: number
}

type PlayerOsdProps = {
  title: string
  hidden: boolean
  playback: PlaybackState
  qualityIdx: number
  showQuality: boolean
  subtitleMenu: PlayerSubtitleMenuState | null
  sourceFiles?: PlayerSourceFile[]
  currentFileId?: number | null
  onTogglePlay: () => void
  onSkip: (seconds: number) => void
  onSeek: (seconds: number) => void
  onVolume: (volume: number) => void
  onToggleMute: () => void
  onRate: (rate: number) => void
  onQuality: (idx: number) => void
  onSourceChange?: (fileId: number) => void
  onFullscreen: () => void
}

type MenuName = 'speed' | 'quality' | 'subtitle' | 'source' | null

const SPEEDS = [0.5, 1, 1.25, 1.5, 2]
const DELAYS = [-5, -3, -2, -1, -0.5, 0, 0.5, 1, 2, 3, 5]

function fmt(seconds: number) {
  if (!Number.isFinite(seconds) || seconds <= 0) return '00:00'
  const total = Math.floor(seconds)
  const h = Math.floor(total / 3600)
  const m = Math.floor((total % 3600) / 60)
  const s = total % 60
  if (h > 0) return `${h}:${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}`
  return `${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}`
}

function rateLabel(rate: number) {
  return Number.isInteger(rate) ? String(rate) : String(rate)
}

function clamp(value: number, min: number, max: number) {
  return Math.min(max, Math.max(min, value))
}

function CheckMark({ active }: { active: boolean }) {
  return <Check className={active ? 'pop-check active' : 'pop-check'} />
}

function RewindIcon() {
  return (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <polyline points="1 4 1 10 7 10" />
      <path d="M3.51 15a9 9 0 1 0 2.13-9.36L1 10" />
    </svg>
  )
}

function ForwardIcon() {
  return (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <polyline points="23 4 23 10 17 10" />
      <path d="M20.49 15a9 9 0 1 1-2.13-9.36L23 10" />
    </svg>
  )
}

export function PlayerOsd({
  title,
  hidden,
  playback,
  qualityIdx,
  showQuality,
  subtitleMenu,
  sourceFiles,
  currentFileId,
  onTogglePlay,
  onSkip,
  onSeek,
  onVolume,
  onToggleMute,
  onRate,
  onQuality,
  onSourceChange,
  onFullscreen,
}: PlayerOsdProps) {
  const [openMenu, setOpenMenu] = useState<MenuName>(null)
  const progressRef = useRef<HTMLDivElement>(null)
  const volumeRef = useRef<HTMLDivElement>(null)

  const duration = playback.duration || 0
  const progressPercent = duration > 0 ? clamp((playback.currentTime / duration) * 100, 0, 100) : 0
  const volumePercent = playback.muted ? 0 : Math.round(playback.volume * 100)
  const currentSource = sourceFiles?.find((source) => source.id === currentFileId)

  const toggleMenu = (menu: Exclude<MenuName, null>) => {
    setOpenMenu((current) => (current === menu ? null : menu))
  }

  const seekFromClientX = (clientX: number) => {
    const rect = progressRef.current?.getBoundingClientRect()
    if (!rect || duration <= 0) return
    onSeek(clamp((clientX - rect.left) / rect.width, 0, 1) * duration)
  }

  const setVolumeFromClientX = (clientX: number) => {
    const rect = volumeRef.current?.getBoundingClientRect()
    if (!rect) return
    onVolume(clamp((clientX - rect.left) / rect.width, 0, 1))
  }

  const startProgressDrag = (event: React.PointerEvent<HTMLDivElement>) => {
    event.stopPropagation()
    seekFromClientX(event.clientX)
    const move = (ev: PointerEvent) => seekFromClientX(ev.clientX)
    const up = () => {
      document.removeEventListener('pointermove', move)
      document.removeEventListener('pointerup', up)
    }
    document.addEventListener('pointermove', move)
    document.addEventListener('pointerup', up)
  }

  const startVolumeDrag = (event: React.PointerEvent<HTMLDivElement>) => {
    event.stopPropagation()
    setVolumeFromClientX(event.clientX)
    const move = (ev: PointerEvent) => setVolumeFromClientX(ev.clientX)
    const up = () => {
      document.removeEventListener('pointermove', move)
      document.removeEventListener('pointerup', up)
    }
    document.addEventListener('pointermove', move)
    document.addEventListener('pointerup', up)
  }

  return (
    <div className={hidden ? 'osd hidden' : 'osd'}>
      <div className="osd-top" onClick={(event) => event.stopPropagation()}>
        <span className="osd-label">{title || '正在播放'}</span>
        <span className="osd-label">{fmt(playback.currentTime)} / {fmt(duration)}</span>
      </div>

      <div className="osd-bottom" onClick={(event) => event.stopPropagation()}>
        <div className="progress-row">
          <span className="osd-time current">{fmt(playback.currentTime)}</span>
          <div ref={progressRef} className="progress-track" onPointerDown={startProgressDrag} onClick={(event) => event.stopPropagation()}>
            <div className="progress-buffered" style={{ width: `${playback.bufferedPercent}%` }} />
            <div className="progress-fill" style={{ width: `${progressPercent}%` }} />
            <div className="progress-thumb" style={{ left: `${progressPercent}%` }} />
          </div>
          <span className="osd-time remain">{fmt(Math.max(0, duration - playback.currentTime))}</span>
        </div>

        <div className="ctrl-row">
          <div className="ctrl-group">
            <button className="ctrl-btn" onClick={(event) => { event.stopPropagation(); onSkip(-10) }} title="后退 10 秒" aria-label="后退 10 秒">
              <RewindIcon />
            </button>
            <button className="ctrl-btn play-btn" onClick={(event) => { event.stopPropagation(); onTogglePlay() }} title="播放/暂停" aria-label="播放/暂停">
              {playback.paused ? <Play fill="currentColor" /> : <Pause fill="currentColor" />}
            </button>
            <button className="ctrl-btn" onClick={(event) => { event.stopPropagation(); onSkip(10) }} title="快进 10 秒" aria-label="快进 10 秒">
              <ForwardIcon />
            </button>

            <div className="vol-group">
              <button className="ctrl-btn" onClick={(event) => { event.stopPropagation(); onToggleMute() }} title="音量" aria-label="音量">
                {playback.muted || playback.volume === 0 ? <VolumeX /> : <Volume2 />}
              </button>
              <div className="vol-slider-wrap">
                <div ref={volumeRef} className="vol-slider" onPointerDown={startVolumeDrag} onClick={(event) => event.stopPropagation()}>
                  <div className="vol-slider-fill" style={{ width: `${volumePercent}%` }} />
                </div>
              </div>
            </div>
          </div>

          <div className="ctrl-group">
            <div className="pop-wrap">
              <button className="ctrl-btn" onClick={(event) => { event.stopPropagation(); toggleMenu('speed') }} title="倍速" aria-label="倍速">
                <span className="speed-label">{rateLabel(playback.playbackRate)}x</span>
              </button>
              {openMenu === 'speed' && (
                <div className="pop-menu" onClick={(event) => event.stopPropagation()}>
                  {SPEEDS.map((speed) => (
                    <button key={speed} className={`pop-item${playback.playbackRate === speed ? ' active' : ''}`} onClick={() => { onRate(speed); setOpenMenu(null) }}>
                      <CheckMark active={playback.playbackRate === speed} />
                      <span>{rateLabel(speed)}x</span>
                    </button>
                  ))}
                </div>
              )}
            </div>

            {showQuality && (
              <div className="pop-wrap">
                <button className="ctrl-btn" onClick={(event) => { event.stopPropagation(); toggleMenu('quality') }} title="清晰度" aria-label="清晰度">
                  <Monitor />
                </button>
                {openMenu === 'quality' && (
                  <div className="pop-menu" onClick={(event) => event.stopPropagation()}>
                    {QUALITIES.map((quality, index) => (
                      <button key={quality.label} className={`pop-item${qualityIdx === index ? ' active' : ''}`} onClick={() => { onQuality(index); setOpenMenu(null) }}>
                        <CheckMark active={qualityIdx === index} />
                        <span>{quality.label}</span>
                      </button>
                    ))}
                  </div>
                )}
              </div>
            )}

            <div className="pop-wrap">
              <button className="ctrl-btn" onClick={(event) => { event.stopPropagation(); toggleMenu('subtitle') }} title="字幕" aria-label="字幕">
                <Captions />
              </button>
              {openMenu === 'subtitle' && (
                <div className="pop-menu subtitle-pop" onClick={(event) => event.stopPropagation()}>
                  <button className={`pop-item${subtitleMenu?.activeSubtitle === 'off' ? ' active' : ''}`} onClick={() => subtitleMenu?.selectSubtitle('off')}>
                    <CheckMark active={subtitleMenu?.activeSubtitle === 'off'} />
                    <span>关闭字幕</span>
                  </button>
                  {subtitleMenu?.options.map((sub, index) => {
                    const value = String(sub.id)
                    const active = subtitleMenu.activeSubtitle === value
                    return (
                      <button key={value} className={`pop-item${active ? ' active' : ''}`} onClick={() => subtitleMenu.selectSubtitle(value)}>
                        <CheckMark active={active} />
                        <span>{subtitleDisplayName(sub, index)}</span>
                      </button>
                    )
                  })}
                  <button className="pop-item" onClick={() => subtitleMenu?.uploadSubtitle()}>
                    <Upload />
                    <span>上传字幕</span>
                  </button>
                  <button className="pop-item" onClick={() => subtitleMenu?.searchOnlineSubtitles()}>
                    <Search />
                    <span>{subtitleMenu?.subtitleSearchLoading ? '搜索中' : '在线搜索'}</span>
                  </button>
                  <div className="subtitle-delay-grid">
                    <span>延迟 {subtitleMenu ? `${subtitleMenu.subtitleDelay >= 0 ? '+' : ''}${subtitleMenu.subtitleDelay.toFixed(1)}s` : '+0.0s'}</span>
                    {DELAYS.map((delay) => (
                      <button
                        key={delay}
                        className={`pop-item${subtitleMenu?.subtitleDelay === delay ? ' active' : ''}`}
                        onClick={() => subtitleMenu?.setSubtitleDelay(delay)}
                      >
                        {delay >= 0 ? '+' : ''}{delay.toFixed(1)}
                      </button>
                    ))}
                  </div>
                  {(subtitleMenu?.subtitleLoading || subtitleMenu?.subtitleError) && (
                    <div className="subtitle-status">
                      {subtitleMenu.subtitleLoading ? '字幕加载中' : subtitleMenu.subtitleError}
                    </div>
                  )}
                </div>
              )}
            </div>

            {sourceFiles && sourceFiles.length > 1 && (
              <div className="pop-wrap">
                <button className="ctrl-btn source-btn" onClick={(event) => { event.stopPropagation(); toggleMenu('source') }} title="视频源" aria-label="视频源">
                  {currentSource?.label || '源'}
                </button>
                {openMenu === 'source' && (
                  <div className="pop-menu source-pop" onClick={(event) => event.stopPropagation()}>
                    {sourceFiles.map((source) => {
                      const active = source.id === currentFileId
                      return (
                        <button key={source.id} className={`pop-item${active ? ' active' : ''}`} onClick={() => { onSourceChange?.(source.id); setOpenMenu(null) }}>
                          <CheckMark active={active} />
                          <span title={source.fullLabel || source.label}>{source.fullLabel || source.label}</span>
                        </button>
                      )
                    })}
                  </div>
                )}
              </div>
            )}

            <button className="ctrl-btn" onClick={(event) => { event.stopPropagation(); onFullscreen() }} title="全屏" aria-label="全屏">
              <Maximize />
            </button>
          </div>
        </div>
      </div>
    </div>
  )
}
