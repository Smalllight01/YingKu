import React, { useCallback, useEffect, useRef, useState } from 'react'
import { Loader2 } from 'lucide-react'
import Artplayer from 'artplayer'
import Hls from 'hls.js'
import type { MediaItemDetail } from '@/types/media'
import { formatYear } from '@/types/media'
import { ArtPlayerBridge } from './ArtPlayerBridge'
import { PlayerOsd } from './PlayerOsd'
import type { ArtplayerInstance, PlayerSourceFile, PlayerSubtitleMenuState, SubtitleTrack } from './types'
import { cn, destroyPlayerResources, stopVideoElement } from './utils'

type PlayerFrameProps = {
  playUrl: string | undefined
  urlsLoading: boolean
  item: MediaItemDetail | undefined
  mediaId: number
  fileId?: number | null
  resumePosition: number
  fallbackDuration: number | null
  subtitles: SubtitleTrack[]
  qualityIdx: number
  setQualityIdx: (idx: number) => void
  seekTimeRef: { current: number }
  serverSeekOffset: number
  restartStreamAt?: (seconds: number) => void
  sourceFiles?: PlayerSourceFile[]
  currentFileId?: number | null
  onSourceChange?: (fileId: number) => void
}

type PlaybackState = {
  paused: boolean
  currentTime: number
  duration: number
  bufferedPercent: number
  volume: number
  muted: boolean
  playbackRate: number
}

const initialPlayback: PlaybackState = {
  paused: true,
  currentTime: 0,
  duration: 0,
  bufferedPercent: 0,
  volume: 1,
  muted: false,
  playbackRate: 1,
}

function clamp(value: number, min: number, max: number) {
  return Math.min(max, Math.max(min, value))
}

function isEditableTarget(target: EventTarget | null) {
  const el = target as HTMLElement | null
  if (!el) return false
  return !!el.closest('input, textarea, select, [contenteditable="true"]')
}

export function PlayerFrame({
  playUrl,
  urlsLoading,
  item,
  mediaId,
  fileId,
  resumePosition,
  fallbackDuration,
  subtitles,
  qualityIdx,
  setQualityIdx,
  seekTimeRef,
  serverSeekOffset,
  restartStreamAt,
  sourceFiles,
  currentFileId,
  onSourceChange,
}: PlayerFrameProps) {
  const frameRef = useRef<HTMLDivElement>(null)
  const videoRef = useRef<HTMLVideoElement>(null)
  const artContainerRef = useRef<HTMLDivElement>(null)
  const artRef = useRef<ArtplayerInstance | null>(null)
  const hlsRef = useRef<Hls | null>(null)
  const seekDoneRef = useRef(false)
  const hideControlsTimerRef = useRef<number | null>(null)

  const [hideControls, setHideControls] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [playerReloadTick, setPlayerReloadTick] = useState(0)
  const [playback, setPlayback] = useState<PlaybackState>(initialPlayback)
  const [subtitleMenu, setSubtitleMenu] = useState<PlayerSubtitleMenuState | null>(null)

  const clearHideControlsTimer = useCallback(() => {
    if (hideControlsTimerRef.current !== null) {
      window.clearTimeout(hideControlsTimerRef.current)
      hideControlsTimerRef.current = null
    }
  }, [])

  const showControls = useCallback((autoHide = true) => {
    clearHideControlsTimer()
    setHideControls(false)
    const el = videoRef.current
    if (autoHide && el && !el.paused) {
      hideControlsTimerRef.current = window.setTimeout(() => {
        setHideControls(true)
        hideControlsTimerRef.current = null
      }, 2500)
    }
  }, [clearHideControlsTimer])

  const syncPlayback = useCallback(() => {
    const el = videoRef.current
    if (!el) return

    const localDuration = el.duration && Number.isFinite(el.duration) ? el.duration : 0
    const duration = localDuration > 0 ? localDuration + serverSeekOffset : (fallbackDuration || 0)
    const currentTime = Math.max(0, (el.currentTime || 0) + serverSeekOffset)
    let bufferedEnd = 0
    if (el.buffered.length > 0) {
      try {
        bufferedEnd = el.buffered.end(el.buffered.length - 1) + serverSeekOffset
      } catch {
        bufferedEnd = 0
      }
    }
    const bufferedPercent = duration > 0 ? clamp((bufferedEnd / duration) * 100, 0, 100) : 0

    seekTimeRef.current = currentTime
    setPlayback({
      paused: el.paused,
      currentTime,
      duration,
      bufferedPercent,
      volume: el.volume,
      muted: el.muted,
      playbackRate: el.playbackRate || 1,
    })
  }, [fallbackDuration, seekTimeRef, serverSeekOffset])

  const seekTo = useCallback((seconds: number) => {
    const el = videoRef.current
    const target = Math.max(0, Math.floor(seconds))
    seekTimeRef.current = target

    if (restartStreamAt) {
      restartStreamAt(target)
      showControls()
      return
    }

    if (el) {
      const localTarget = clamp(target - serverSeekOffset, 0, Number.isFinite(el.duration) ? el.duration || target : target)
      el.currentTime = localTarget
    }
    syncPlayback()
    showControls()
  }, [restartStreamAt, seekTimeRef, serverSeekOffset, showControls, syncPlayback])

  const togglePlay = useCallback(() => {
    const el = videoRef.current
    if (!el) return
    if (el.paused) {
      el.play().catch(() => showControls(false))
    } else {
      el.pause()
    }
    syncPlayback()
    showControls()
  }, [showControls, syncPlayback])

  const skip = useCallback((seconds: number) => {
    seekTo((seekTimeRef.current || playback.currentTime || 0) + seconds)
  }, [playback.currentTime, seekTimeRef, seekTo])

  const setVolume = useCallback((volume: number) => {
    const el = videoRef.current
    if (!el) return
    const nextVolume = clamp(volume, 0, 1)
    el.volume = nextVolume
    el.muted = nextVolume === 0 ? true : false
    syncPlayback()
    showControls()
  }, [showControls, syncPlayback])

  const toggleMute = useCallback(() => {
    const el = videoRef.current
    if (!el) return
    el.muted = !el.muted
    if (!el.muted && el.volume === 0) el.volume = 0.8
    syncPlayback()
    showControls()
  }, [showControls, syncPlayback])

  const setRate = useCallback((rate: number) => {
    const el = videoRef.current
    if (!el) return
    el.playbackRate = rate
    syncPlayback()
    showControls()
  }, [showControls, syncPlayback])

  const toggleFullscreen = useCallback(() => {
    const frame = frameRef.current
    if (document.fullscreenElement) {
      document.exitFullscreen().catch(() => {})
      return
    }
    frame?.requestFullscreen().catch(() => {
      const art = artRef.current
      if (art) art.fullscreenWeb = !art.fullscreenWeb
    })
  }, [])

  const handleVideoAreaClick = useCallback((event: React.MouseEvent) => {
    if ((event.target as HTMLElement).closest('button, input, select, .osd-top, .osd-bottom, .pop-menu, .pop-wrap, .progress-track, .vol-slider')) return
    togglePlay()
  }, [togglePlay])

  const hideControlsIfPlaying = useCallback(() => {
    const el = videoRef.current
    if (el && !el.paused) setHideControls(true)
  }, [])

  useEffect(() => () => clearHideControlsTimer(), [clearHideControlsTimer])

  useEffect(() => {
    const container = artContainerRef.current
    if (!container || !playUrl) return

    const isHls = playUrl.includes('.m3u8') || playUrl.includes('transcode')
    const isIOS = /iPad|iPhone|iPod/.test(navigator.userAgent)
    const isSafari = /^((?!chrome|android).)*safari/i.test(navigator.userAgent) && !/CriOS|FxiOS|OPiOS|mercury/i.test(navigator.userAgent)

    const initialSeek = Math.max(0, Math.floor(seekTimeRef.current || resumePosition || 0))
    seekDoneRef.current = false
    setError(null)
    destroyPlayerResources(artRef.current, videoRef.current, hlsRef.current)
    artRef.current = null
    videoRef.current = null
    hlsRef.current = null
    container.innerHTML = ''

    const art = new Artplayer({
      container,
      url: playUrl,
      type: isHls ? 'm3u8' : 'mp4',
      autoplay: true,
      muted: false,
      volume: playback.volume || 1,
      playsInline: true,
      hotkey: false,
      theme: '#0071e3',
      setting: false,
      playbackRate: false,
      fullscreen: false,
      fullscreenWeb: false,
      subtitleOffset: false,
      backdrop: false,
      autoPlayback: false,
      moreVideoAttr: {
        controls: false,
        playsInline: true,
        preload: 'metadata',
        muted: false,
      },
      customType: {
        m3u8(video, url) {
          if (Hls.isSupported() && !isIOS && !isSafari) {
            const hls = new Hls({
              manifestLoadingTimeOut: 20000,
              manifestLoadingMaxRetry: 3,
              manifestLoadingRetryDelay: 1000,
              fragLoadingMaxRetry: 5,
              fragLoadingRetryDelay: 1000,
              levelLoadingMaxRetry: 3,
              levelLoadingRetryDelay: 1000,
              videoPreference: { preferHDR: true },
            })
            hls.loadSource(url)
            hls.attachMedia(video)
            hlsRef.current = hls
            hls.on(Hls.Events.ERROR, (_event, data: { fatal: boolean; type?: string }) => {
              if (data.fatal) {
                if (data.type === Hls.ErrorTypes.NETWORK_ERROR) {
                  hls.startLoad()
                } else if (data.type === Hls.ErrorTypes.MEDIA_ERROR) {
                  setError('视频流解码失败')
                  hls.destroy()
                  hlsRef.current = null
                }
              }
            })
          } else {
            video.src = url
          }
        },
      },
    }, (readyArt) => {
      videoRef.current = readyArt.video
      readyArt.muted = false
      readyArt.volume = playback.volume || 1
      if (!seekDoneRef.current && initialSeek > 1) {
        seekDoneRef.current = true
        readyArt.currentTime = Math.max(0, initialSeek - serverSeekOffset)
      }
      setPlayerReloadTick((value) => value + 1)
      readyArt.play().then(() => showControls()).catch(() => showControls(false))
    })

    artRef.current = art
    videoRef.current = art.video
    setPlayerReloadTick((value) => value + 1)

    art.on('error', () => {
      const mediaError = art.video?.error
      setError(mediaError?.message || '视频加载失败')
    })
    art.on('loadedmetadata', () => {
      if (!seekDoneRef.current && initialSeek > 1) {
        seekDoneRef.current = true
        art.currentTime = Math.max(0, initialSeek - serverSeekOffset)
      }
      syncPlayback()
    })
    art.on('canplay', () => {
      if (!seekDoneRef.current && initialSeek > 1) {
        seekDoneRef.current = true
        art.currentTime = Math.max(0, initialSeek - serverSeekOffset)
      }
      syncPlayback()
    })
    art.on('play', () => { syncPlayback(); showControls() })
    art.on('pause', () => { syncPlayback(); showControls(false) })

    return () => {
      if (hlsRef.current) {
        try { hlsRef.current.destroy() } catch { /* ignore */ }
      }
      stopVideoElement(art?.video || videoRef.current)
      if (art) {
        try { art.destroy(false) } catch { /* ignore */ }
      }
      container.innerHTML = ''
    }
  }, [playUrl, resumePosition, seekTimeRef, serverSeekOffset, showControls, syncPlayback])

  useEffect(() => {
    const el = videoRef.current
    if (!el) return

    const events = ['play', 'playing', 'pause', 'waiting', 'canplay', 'loadeddata', 'loadedmetadata', 'progress', 'volumechange', 'timeupdate', 'durationchange', 'ratechange', 'seeking', 'seeked', 'error'] as const
    events.forEach((eventName) => el.addEventListener(eventName, syncPlayback))
    const timer = window.setInterval(syncPlayback, 500)
    syncPlayback()

    return () => {
      window.clearInterval(timer)
      events.forEach((eventName) => el.removeEventListener(eventName, syncPlayback))
    }
  }, [playerReloadTick, syncPlayback])

  useEffect(() => {
    const handleKeyDown = (event: KeyboardEvent) => {
      if (isEditableTarget(event.target)) return
      switch (event.code) {
        case 'Space':
          event.preventDefault()
          togglePlay()
          break
        case 'ArrowLeft':
          event.preventDefault()
          skip(-10)
          break
        case 'ArrowRight':
          event.preventDefault()
          skip(10)
          break
        case 'ArrowUp':
          event.preventDefault()
          setVolume((videoRef.current?.volume ?? playback.volume) + 0.1)
          break
        case 'ArrowDown':
          event.preventDefault()
          setVolume((videoRef.current?.volume ?? playback.volume) - 0.1)
          break
        case 'KeyM':
          toggleMute()
          break
        case 'KeyF':
          toggleFullscreen()
          break
        default:
          break
      }
    }
    document.addEventListener('keydown', handleKeyDown)
    return () => document.removeEventListener('keydown', handleKeyDown)
  }, [playback.volume, setVolume, skip, toggleFullscreen, toggleMute, togglePlay])

  useEffect(() => () => {
    document.querySelectorAll('video').forEach((video) => {
      try {
        video.pause()
        video.muted = true
        video.src = ''
        video.srcObject = null
        video.removeAttribute('src')
        video.load()
      } catch { /* ignore */ }
    })
    if (hlsRef.current) {
      try { hlsRef.current.destroy() } catch { /* ignore */ }
    }
    if (artRef.current) {
      try { artRef.current.destroy(true) } catch { /* ignore */ }
    }
    if (videoRef.current) {
      try { videoRef.current.pause(); videoRef.current.removeAttribute('src'); videoRef.current.load() } catch { /* ignore */ }
    }
    hlsRef.current = null
    artRef.current = null
    videoRef.current = null
  }, [])

  if (urlsLoading) {
    return <div className="player-frame"><div className="player-video-area"><Loader2 className="h-8 w-8 animate-spin text-muted" /></div></div>
  }
  if (!playUrl) {
    return <div className="player-frame"><div className="player-video-area"><span className="text-sm text-fg-secondary">没有可播放的视频源</span></div></div>
  }

  return (
    <div ref={frameRef} className={cn('player-frame player-wrap', hideControls && 'hide-controls')}>
      <div
        className="player-video-area"
        onClick={handleVideoAreaClick}
        onMouseMove={() => showControls()}
        onMouseEnter={() => showControls(false)}
        onMouseLeave={hideControlsIfPlaying}
        onTouchStart={() => showControls()}
      >
        <div ref={artContainerRef} className="player-art" />
        <PlayerOsd
          title={item?.title || '正在播放'}
          hidden={hideControls}
          playback={playback}
          qualityIdx={qualityIdx}
          showQuality={!!restartStreamAt}
          subtitleMenu={subtitleMenu}
          sourceFiles={sourceFiles}
          currentFileId={currentFileId}
          onTogglePlay={togglePlay}
          onSkip={skip}
          onSeek={seekTo}
          onVolume={setVolume}
          onToggleMute={toggleMute}
          onRate={setRate}
          onQuality={setQualityIdx}
          onSourceChange={onSourceChange}
          onFullscreen={toggleFullscreen}
        />
        <ArtPlayerBridge
          videoRef={videoRef}
          artRef={artRef}
          mediaId={mediaId}
          fileId={fileId}
          fallbackDuration={fallbackDuration}
          subtitles={subtitles}
          seekTimeRef={seekTimeRef}
          playerReloadTick={playerReloadTick}
          serverSeekOffset={serverSeekOffset}
          itemTitle={item?.title}
          itemYear={item?.release_date ? formatYear(item.release_date) : undefined}
          onSubtitleStateChange={setSubtitleMenu}
        />
      </div>
      {error && (
        <div className="player-error-overlay">
          <div className="player-error-card">
            <p>{error}</p>
            <button
              className="btn-pill"
              onClick={() => {
                setError(null)
                if (videoRef.current && playUrl) {
                  videoRef.current.src = playUrl
                  videoRef.current.play()
                }
              }}
            >
              重试
            </button>
          </div>
        </div>
      )}
    </div>
  )
}
