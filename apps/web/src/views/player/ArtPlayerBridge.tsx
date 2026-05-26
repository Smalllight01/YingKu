import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { downloadSubtitle, searchOnlineSubtitles, updateProgress } from '@/api/endpoints'
import type { SubtitleSearchResult } from '@/api/endpoints'
import type { ArtplayerInstance, PlayerSubtitleMenuState, PlayerSubtitleTrack, SubtitleTrack } from './types'
import {
  clearPlayerSubtitleTracks,
  decodeSubtitleBuffer,
  populateTextTrack,
  shiftVttText,
  subtitleDisplayName,
  subtitleTextToVtt,
} from './utils'

type ArtPlayerBridgeProps = {
  videoRef: React.RefObject<HTMLVideoElement | null>
  artRef?: React.RefObject<ArtplayerInstance | null>
  mediaId: number
  fileId?: number | null
  fallbackDuration: number | null
  subtitles: SubtitleTrack[]
  seekTimeRef: { current: number }
  playerReloadTick: number
  serverSeekOffset: number
  itemTitle?: string
  itemYear?: string
  onSubtitleStateChange?: (state: PlayerSubtitleMenuState | null) => void
}

export function ArtPlayerBridge({
  videoRef,
  artRef,
  mediaId,
  fileId,
  fallbackDuration,
  subtitles,
  seekTimeRef,
  playerReloadTick,
  serverSeekOffset,
  itemTitle,
  itemYear,
  onSubtitleStateChange,
}: ArtPlayerBridgeProps) {
  const [paused, setPaused] = useState(true)
  const [currentTime, setCurrentTime] = useState(0)
  const [duration, setDuration] = useState(0)
  const [activeSubtitle, setActiveSubtitle] = useState<string>('off')
  const [subtitleLoading, setSubtitleLoading] = useState(false)
  const [subtitleError, setSubtitleError] = useState<string | null>(null)
  const [subtitleDelay, setSubtitleDelay] = useState(0)
  const [uploadedSubtitles, setUploadedSubtitles] = useState<PlayerSubtitleTrack[]>([])
  const [onlineSubtitles, setOnlineSubtitles] = useState<PlayerSubtitleTrack[]>([])
  const [subtitleSearchLoading, setSubtitleSearchLoading] = useState(false)

  const lastSaveRef = useRef(0)
  const maxDurRef = useRef(0)
  const subtitleUrlCacheRef = useRef<Map<string, string>>(new Map())
  const activeSubtitleObjectUrlRef = useRef<string | null>(null)
  const saveProgressRef = useRef<() => void>(() => {})
  const subtitleUploadInputRef = useRef<HTMLInputElement | null>(null)

  const playableSubtitles = useMemo(
    () => subtitles.filter((s) => s.source !== 'embedded' && s.playable !== false && !!s.content_url),
    [subtitles],
  )
  const subtitleOptions = useMemo(() => playableSubtitles as PlayerSubtitleTrack[], [playableSubtitles])
  const allSubtitleOptions = useMemo(
    () => [...subtitleOptions, ...uploadedSubtitles, ...onlineSubtitles],
    [onlineSubtitles, subtitleOptions, uploadedSubtitles],
  )

  const clearActiveSubtitle = useCallback(() => {
    const art = artRef?.current
    if (art) {
      art.subtitle.show = false
      art.subtitle.url = ''
    }
    const el = videoRef.current
    if (el) clearPlayerSubtitleTracks(el)
    if (activeSubtitleObjectUrlRef.current) {
      URL.revokeObjectURL(activeSubtitleObjectUrlRef.current)
      activeSubtitleObjectUrlRef.current = null
    }
  }, [artRef, videoRef])

  const showSubtitleText = useCallback(async (text: string, selected: PlayerSubtitleTrack) => {
    const shiftedText = shiftVttText(text, serverSeekOffset, subtitleDelay)
    const art = artRef?.current
    if (!art) {
      const el = videoRef.current
      if (el) populateTextTrack(el, text, serverSeekOffset, subtitleDelay)
      return
    }

    if (activeSubtitleObjectUrlRef.current) {
      URL.revokeObjectURL(activeSubtitleObjectUrlRef.current)
      activeSubtitleObjectUrlRef.current = null
    }
    const blobUrl = URL.createObjectURL(new Blob([shiftedText], { type: 'text/vtt;charset=utf-8' }))
    activeSubtitleObjectUrlRef.current = blobUrl
    art.subtitle.show = true
    await art.subtitle.switch(blobUrl, {
      type: 'vtt',
      name: subtitleDisplayName(selected),
      escape: false,
    })
  }, [artRef, serverSeekOffset, subtitleDelay, videoRef])

  useEffect(() => () => {
    saveProgressRef.current()
    clearActiveSubtitle()
    onSubtitleStateChange?.(null)
  }, [clearActiveSubtitle, onSubtitleStateChange])

  const handleSubtitleUpload = useCallback(async (file: File) => {
    const ext = file.name.toLowerCase().split('.').pop()
    if (!ext || !['srt', 'ass', 'ssa', 'vtt'].includes(ext)) {
      setSubtitleError('请选择 srt、ass、ssa 或 vtt 字幕文件')
      return
    }
    try {
      const raw = decodeSubtitleBuffer(await file.arrayBuffer())
      const vtt = subtitleTextToVtt(raw, file.name)
      const track: PlayerSubtitleTrack = {
        id: `upload:${Date.now()}:${file.name}`,
        media_item_id: mediaId,
        label: file.name,
        language: 'chi',
        source: 'upload',
        text: vtt,
        playable: true,
      }
      setUploadedSubtitles((items) => [track, ...items.filter((item) => item.label !== file.name)])
      setActiveSubtitle(String(track.id))
      setSubtitleError(null)
    } catch (err) {
      setSubtitleError(err instanceof Error ? err.message : '字幕加载失败')
    }
  }, [mediaId])

  const triggerSubtitleUpload = useCallback(() => {
    subtitleUploadInputRef.current?.click()
  }, [])

  const searchOnline = useCallback(async () => {
    const query = (itemTitle || '').trim()
    if (!query) return '没有影片标题'
    setSubtitleSearchLoading(true)
    setSubtitleError(null)
    try {
      const results = await searchOnlineSubtitles({
        provider: 'default',
        title: query,
        year: itemYear,
        language: 'chi',
      })
      const mapped: PlayerSubtitleTrack[] = results.filter((result) => {
        const name = result.title || result.release_name || ''
        return /\.(srt|ass|ssa|vtt)$/i.test(name)
      }).map((result: SubtitleSearchResult, idx) => ({
        id: `online:${result.provider}:${result.file_id ?? idx}`,
        media_item_id: mediaId,
        label: result.title,
        language: result.language || 'chi',
        source: 'online',
        provider: result.provider,
        online_file_id: result.file_id,
        release_name: result.release_name,
        playable: true,
      }))
      setOnlineSubtitles(mapped)
      setSubtitleSearchLoading(false)
      return mapped.length > 0 ? `找到 ${mapped.length} 条` : '没有结果'
    } catch (err) {
      const message = err instanceof Error ? err.message : '在线搜索失败'
      setSubtitleSearchLoading(false)
      setSubtitleError(message)
      return message
    }
  }, [itemTitle, itemYear, mediaId])

  useEffect(() => {
    const el = videoRef.current
    if (!el) return

    const sync = () => {
      const dur = (el.duration && Number.isFinite(el.duration)) ? el.duration : 0
      const effectiveTime = (el.currentTime || 0) + serverSeekOffset
      setPaused(el.paused)
      setCurrentTime(effectiveTime)
      seekTimeRef.current = effectiveTime
      const effectiveDur = dur > 0 ? dur + serverSeekOffset : 0
      if (effectiveDur > 0) {
        setDuration(effectiveDur)
        if (effectiveDur > maxDurRef.current) maxDurRef.current = effectiveDur
      } else if (fallbackDuration && fallbackDuration > 0) {
        setDuration(fallbackDuration)
        if (fallbackDuration > maxDurRef.current) maxDurRef.current = fallbackDuration
      }
    }

    sync()
    const events = ['play', 'playing', 'pause', 'waiting', 'canplay', 'loadeddata', 'loadedmetadata', 'volumechange', 'timeupdate', 'durationchange', 'ratechange', 'seeking', 'seeked', 'error'] as const
    events.forEach((ev) => el.addEventListener(ev, sync))
    const iv = window.setInterval(sync, 500)
    return () => {
      window.clearInterval(iv)
      events.forEach((ev) => el.removeEventListener(ev, sync))
    }
  }, [fallbackDuration, videoRef, serverSeekOffset, playerReloadTick, seekTimeRef])

  useEffect(() => {
    if (allSubtitleOptions.length === 0) {
      setActiveSubtitle('off')
      return
    }
    setActiveSubtitle((current) => {
      if (current !== 'off' && allSubtitleOptions.some((sub) => String(sub.id) === current)) return current
      const preferred = allSubtitleOptions.find((sub) => sub.language === 'chi') || allSubtitleOptions[0]
      return preferred ? String(preferred.id) : 'off'
    })
  }, [allSubtitleOptions])

  useEffect(() => {
    const videoEl = videoRef.current
    if (!videoEl) return

    if (activeSubtitle === 'off') {
      setSubtitleLoading(false)
      setSubtitleError(null)
      clearActiveSubtitle()
      return
    }

    const selected = allSubtitleOptions.find((sub) => String(sub.id) === activeSubtitle)
    if (!selected) {
      setSubtitleLoading(false)
      setSubtitleError(null)
      return
    }
    if (!selected.content_url && !selected.text && selected.source !== 'online') {
      setSubtitleLoading(false)
      setSubtitleError(null)
      return
    }

    const isServerSubtitle = selected.source !== 'upload' && selected.source !== 'online'
    const cacheKey = String(selected.id)
    const cached = selected.text || subtitleUrlCacheRef.current.get(cacheKey)
    if (cached) {
      showSubtitleText(cached, selected).catch((err: unknown) => {
        setSubtitleError(err instanceof Error ? err.message : '字幕加载失败')
      })
      setSubtitleLoading(false)
      setSubtitleError(null)
      return
    }

    let cancelled = false
    const controller = new AbortController()
    let timeoutId: number | undefined

    async function loadSubtitle() {
      setSubtitleLoading(true)
      setSubtitleError(null)

      try {
        let text = ''
        if (selected.source === 'online') {
          if (!selected.online_file_id) throw new Error('在线字幕缺少 file_id')
          const downloaded = await downloadSubtitle({
            provider: selected.provider || 'default',
            file_id: selected.online_file_id,
            language: selected.language || 'chi',
            file_name: selected.label,
            media_item_id: mediaId,
          })
          text = downloaded.content
          selected.label = downloaded.label || selected.label
          subtitleUrlCacheRef.current.set(cacheKey, text)
        } else {
          const url = selected.content_url
          if (!url) throw new Error('Subtitle URL is not available')
          timeoutId = window.setTimeout(() => controller.abort(), 120000)
          const res = await fetch(url, { signal: controller.signal })
          if (!res.ok) {
            let detail = `HTTP ${res.status}`
            try {
              const data = await res.json()
              detail = data.detail || detail
            } catch {
              // ignore non-json subtitle errors
            }
            throw new Error(detail)
          }
          text = await res.text()
        }
        if (!text || text.trim().length < 8) throw new Error('Subtitle content is empty')
        if (isServerSubtitle) subtitleUrlCacheRef.current.set(cacheKey, text)
        if (cancelled) return
        await showSubtitleText(text, selected)
        setSubtitleLoading(false)
        setSubtitleError(null)
      } catch (err: unknown) {
        if (cancelled) return
        setSubtitleLoading(false)
        if (err instanceof DOMException && err.name === 'AbortError') {
          setSubtitleError('Subtitle request timed out')
        } else {
          setSubtitleError(err instanceof Error ? err.message : '字幕加载失败')
        }
      } finally {
        if (timeoutId !== undefined) window.clearTimeout(timeoutId)
      }
    }

    loadSubtitle()
    return () => {
      cancelled = true
      controller.abort()
      if (timeoutId !== undefined) window.clearTimeout(timeoutId)
    }
  }, [activeSubtitle, videoRef, allSubtitleOptions, playerReloadTick, serverSeekOffset, subtitleDelay, mediaId, clearActiveSubtitle, showSubtitleText])

  const getEffectivePosition = useCallback(() => {
    const el = videoRef.current
    if (!el) return currentTime
    return Math.max(0, (el.currentTime || 0) + serverSeekOffset)
  }, [currentTime, serverSeekOffset, videoRef])

  const getEffectiveDuration = useCallback(() => {
    const el = videoRef.current
    const localDuration = el?.duration && Number.isFinite(el.duration) ? el.duration : 0
    const streamDuration = localDuration > 0 ? localDuration + serverSeekOffset : 0
    return Math.max(maxDurRef.current, duration, streamDuration, fallbackDuration || 0)
  }, [duration, fallbackDuration, serverSeekOffset, videoRef])

  const saveProgressAt = useCallback((position?: number) => {
    const pos = typeof position === 'number' && Number.isFinite(position) ? Math.max(0, position) : getEffectivePosition()
    const dur = getEffectiveDuration()
    if (dur <= 0) return
    lastSaveRef.current = Date.now()
    updateProgress(mediaId, {
      file_id: fileId,
      position_seconds: Math.round(pos),
      duration_seconds: Math.round(dur),
      is_finished: dur > 0 && pos / dur > 0.92,
    }, fileId || undefined).catch(() => {})
  }, [fileId, getEffectiveDuration, getEffectivePosition, mediaId])

  useEffect(() => {
    saveProgressRef.current = () => saveProgressAt()
  }, [saveProgressAt])

  useEffect(() => {
    if (paused || duration <= 0) return
    const now = Date.now()
    if (now - lastSaveRef.current < 15000) return
    saveProgressAt()
  }, [currentTime, duration, paused, saveProgressAt])

  useEffect(() => {
    if (paused) saveProgressAt()
  }, [paused, saveProgressAt])

  useEffect(() => {
    const saveCurrentProgress = () => saveProgressRef.current()
    const onVisibilityChange = () => {
      if (document.visibilityState === 'hidden') saveCurrentProgress()
    }
    window.addEventListener('pagehide', saveCurrentProgress)
    document.addEventListener('visibilitychange', onVisibilityChange)
    return () => {
      saveCurrentProgress()
      window.removeEventListener('pagehide', saveCurrentProgress)
      document.removeEventListener('visibilitychange', onVisibilityChange)
    }
  }, [])

  useEffect(() => {
    const active = allSubtitleOptions.find((sub) => String(sub.id) === activeSubtitle)
    onSubtitleStateChange?.({
      options: allSubtitleOptions,
      activeSubtitle,
      activeSubtitleLabel: activeSubtitle === 'off' ? '关闭' : subtitleDisplayName(active),
      subtitleDelay,
      subtitleLoading,
      subtitleSearchLoading,
      subtitleError,
      selectSubtitle: setActiveSubtitle,
      uploadSubtitle: triggerSubtitleUpload,
      searchOnlineSubtitles: searchOnline,
      setSubtitleDelay,
    })
  }, [
    activeSubtitle,
    allSubtitleOptions,
    onSubtitleStateChange,
    searchOnline,
    subtitleDelay,
    subtitleError,
    subtitleLoading,
    subtitleSearchLoading,
    triggerSubtitleUpload,
  ])

  return (
    <input
      ref={subtitleUploadInputRef}
      type="file"
      accept=".srt,.ass,.ssa,.vtt,text/vtt"
      className="sr-only"
      tabIndex={-1}
      onChange={(event) => {
        const file = event.currentTarget.files?.[0]
        event.currentTarget.value = ''
        if (file) handleSubtitleUpload(file)
      }}
    />
  )
}
