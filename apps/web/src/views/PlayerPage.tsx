import { useParams, useNavigate, useSearchParams } from '@/lib/react-router-compat'
import { useQuery } from '@tanstack/react-query'
import { useState, useMemo, useRef, useCallback, useEffect } from 'react'
import { getMediaDetail, getMediaList, getPlayUrls, getProgress, getPlaybackInfo } from '@/api/endpoints'
import { detectBrowserCapabilities } from '@/utils/browserCapabilities'
import { TemplateNav } from '@/components/layout/TemplateShell'
import { PlayerFrame } from './player/PlayerFrame'
import { PlayerInfo } from './player/PlayerInfo'
import type { SubtitleTrack } from './player/types'
import { QUALITIES, sourceFileLabel, sourceShortLabel } from './player/utils'
import './player/player.css'

export default function PlayerPage() {
  const { id } = useParams<{ id: string }>()
  const navigate = useNavigate()
  const [searchParams, setSearchParams] = useSearchParams()
  const mediaId = Number(id)
  const fileIdParam = searchParams.get('fileId')
  const parsedFileId = fileIdParam ? Number(fileIdParam) : undefined
  const fileId = parsedFileId && Number.isFinite(parsedFileId) ? parsedFileId : undefined

  const { data: item } = useQuery({
    queryKey: ['media-detail', mediaId],
    queryFn: () => getMediaDetail(mediaId),
    enabled: Number.isFinite(mediaId) && mediaId > 0,
  })
  const { data: related } = useQuery({
    queryKey: ['player-related-media', item?.library_id, item?.type],
    queryFn: () => getMediaList({ library_id: item?.library_id, type: item?.type, page_size: 12 }),
    enabled: !!item,
  })
  const browserCaps = useMemo(() => detectBrowserCapabilities(), [])
  const { data: savedProgress, isLoading: progressLoading } = useQuery({
    queryKey: ['progress', mediaId, fileId || null],
    queryFn: () => getProgress(mediaId, fileId),
    enabled: Number.isFinite(mediaId) && mediaId > 0,
    retry: 1,
    staleTime: 30_000,
  })
  const shouldWaitForResumeFile = !fileId && item?.type === 'tv' && progressLoading
  const selectedFileId = fileId || savedProgress?.file_id || item?.files?.[0]?.id
  const { data: playUrlsData, isLoading: urlsLoading } = useQuery({
    queryKey: ['play-urls', mediaId, selectedFileId, browserCaps],
    queryFn: () => getPlayUrls(mediaId, browserCaps, selectedFileId),
    enabled: Number.isFinite(mediaId) && mediaId > 0 && !!selectedFileId && !shouldWaitForResumeFile,
  })
  const playFiles = useMemo(() => playUrlsData?.files || [], [playUrlsData])
  const selectorFiles = useMemo(() => item?.files || [], [item?.files])
  const currentFile = useMemo(() => {
    if (playFiles.length === 0) return undefined
    return selectedFileId ? playFiles.find(function(f) { return f.file_id === selectedFileId }) || playFiles[0] : playFiles[0]
  }, [playFiles, selectedFileId])
  const needsTranscode = currentFile?.needs_transcode ?? false

  const sourceFilesForPlayer = useMemo(() => {
    if (!item?.files || !currentFile) return undefined
    const sameEpFiles = item.type === 'tv'
      ? item.files.filter(function(f) {
          return (f.season_number ?? 1) === (currentFile.season_number ?? 1)
            && (f.episode_number ?? 0) === (currentFile.episode_number ?? 0)
        })
      : item.files
    if (sameEpFiles.length <= 1) return undefined
    return sameEpFiles.map(function(f, index) {
      return {
        id: f.id,
        label: sourceShortLabel(index),
        fullLabel: sourceFileLabel(f, index),
      }
    })
  }, [item?.files, item?.type, currentFile])
  const forceVideo = currentFile?.force_video ?? false
  useEffect(() => {
    if (!fileId && savedProgress?.file_id) {
      setSearchParams({ fileId: String(savedProgress.file_id) }, { replace: true })
    }
  }, [fileId, savedProgress?.file_id, setSearchParams])
  const resumePosition = useMemo(() => {
    const pos = savedProgress?.position_seconds ?? 0
    if (!Number.isFinite(pos) || pos <= 1 || savedProgress?.is_finished) return 0
    return Math.floor(pos)
  }, [savedProgress?.is_finished, savedProgress?.position_seconds])
  const [qualityIdx, setQualityIdx] = useState(0)
  const seekTimeRef = useRef(0)
  const resumeAppliedRef = useRef(false)
  const [qualitySwitchCount, setQualitySwitchCount] = useState(0)
  const [seekSeconds, setSeekSeconds] = useState(0)
  const currentQuality = QUALITIES[qualityIdx]
  useEffect(() => {
    resumeAppliedRef.current = false
    seekTimeRef.current = 0
    setSeekSeconds(0)
    setQualitySwitchCount(0)
  }, [mediaId, fileId])
  useEffect(() => {
    if (!resumeAppliedRef.current && resumePosition > 1) {
      resumeAppliedRef.current = true
      seekTimeRef.current = resumePosition
      setSeekSeconds(resumePosition)
    }
  }, [resumePosition])
  const playUrl = useMemo(() => {
    if (!currentFile) return undefined
    if (!needsTranscode) return currentFile.url
    const params: string[] = []
    if (qualitySwitchCount > 0) params.push(`reload=${qualitySwitchCount}`)
    if (forceVideo) params.push('force_video=1')
    if (currentQuality.maxWidth > 0) params.push(`max_width=${currentQuality.maxWidth}`)
    const glue = currentFile.transcode_url.includes('?') ? '&' : '?'
    return params.length > 0 ? currentFile.transcode_url + glue + params.join('&') : currentFile.transcode_url
  }, [currentFile, needsTranscode, qualitySwitchCount, forceVideo, currentQuality])
  const restartStreamAt = useCallback((seconds: number) => {
    const t = Number.isFinite(seconds) ? Math.max(0, Math.floor(seconds)) : 0
    seekTimeRef.current = t
    setSeekSeconds(t)
    setQualitySwitchCount((v) => v + 1)
  }, [])
  const switchQuality = useCallback((idx: number) => {
    restartStreamAt(seekTimeRef.current || seekSeconds)
    setQualityIdx(idx)
  }, [restartStreamAt, seekSeconds])
  const serverSeekOffset = useMemo(() => {
    if (!playUrl) return 0
    const m = playUrl.match(/[?&]t=(\d+)/)
    return m ? Number(m[1]) : 0
  }, [playUrl])
  const { data: playbackInfo } = useQuery({
    queryKey: ['playback-info', mediaId],
    queryFn: () => getPlaybackInfo(mediaId),
    enabled: Number.isFinite(mediaId) && mediaId > 0,
  })
  const subtitles = playbackInfo?.subtitle_streams || []

  return (
    <div>
      <TemplateNav />
      <main className="player-page">
        <div className="player-layout">
          <PlayerFrame
            playUrl={playUrl}
            urlsLoading={urlsLoading}
            item={item}
            mediaId={mediaId}
            fileId={selectedFileId}
            resumePosition={resumePosition}
            fallbackDuration={currentFile?.duration ?? null}
            subtitles={(subtitles || []) as SubtitleTrack[]}
            qualityIdx={qualityIdx}
            setQualityIdx={switchQuality}
            seekTimeRef={seekTimeRef}
            serverSeekOffset={serverSeekOffset}
            restartStreamAt={needsTranscode ? restartStreamAt : undefined}
            sourceFiles={sourceFilesForPlayer}
            currentFileId={currentFile?.file_id ?? selectedFileId ?? null}
            onSourceChange={(nextFileId) => setSearchParams({ fileId: String(nextFileId) }, { replace: true })}
          />
          <PlayerInfo
            item={item}
            currentFile={currentFile}
            needsTranscode={needsTranscode}
            selectorFiles={selectorFiles}
            relatedItems={related?.items?.filter((r) => r.id !== item?.id) || []}
            navigate={navigate}
          />
        </div>
      </main>
    </div>
  )
}
