import Artplayer from 'artplayer'
import type Hls from 'hls.js'
import type { ArtplayerInstance, PlayerSubtitleTrack, SubtitleTrack } from './types'

export const QUALITIES = [
  { label: '原画', maxWidth: 0 },
  { label: '1080P', maxWidth: 1920 },
  { label: '720P', maxWidth: 1280 },
  { label: '360P', maxWidth: 640 },
]

export function cn(...classes: Array<string | false | null | undefined>) {
  return classes.filter(Boolean).join(' ')
}

export function clearPlayerSubtitleTracks(video: HTMLVideoElement) {
  for (const track of [...video.textTracks]) {
    if (track.label.startsWith('player-subtitle') || track.label === 'subs' || track.label === 'manualTrack') {
      track.mode = 'disabled'
    }
  }

  video.querySelectorAll('track[data-player-subtitle="true"]').forEach((track) => track.remove())
}

function parseVttTimestamp(value: string): number {
  const match = value.trim().match(/^(?:(\d+):)?(\d{2}):(\d{2})[.](\d{3})/)
  if (!match) return Number.NaN
  const [, hour = '0', minute, second, millisecond] = match
  return Number(hour) * 3600 + Number(minute) * 60 + Number(second) + Number(millisecond) / 1000
}

export function populateTextTrack(video: HTMLVideoElement, vttText: string, offsetSeconds = 0, delaySeconds = 0) {
  clearPlayerSubtitleTracks(video)

  const track = video.addTextTrack('subtitles', 'subs', 'und')
  const offset = Number.isFinite(offsetSeconds) && offsetSeconds > 0 ? offsetSeconds : 0
  const delay = Number.isFinite(delaySeconds) ? delaySeconds : 0
  const normalized = vttText.replace(/\r\n/g, '\n').replace(/\r/g, '\n').replace(/^\uFEFF/, '')
  const blocks = normalized.split(/\n{2,}/)

  for (const rawBlock of blocks) {
    const lines = rawBlock.trim().split('\n').filter(Boolean)
    if (lines.length === 0) continue

    const first = lines[0].trim()
    if (
      first === 'WEBVTT'
      || first.startsWith('NOTE')
      || first.startsWith('STYLE')
      || first.startsWith('REGION')
    ) {
      continue
    }

    const timingLineIndex = lines.findIndex((line) => line.includes('-->'))
    if (timingLineIndex < 0) continue

    const timing = lines[timingLineIndex]
    const [startRaw, endAndSettingsRaw] = timing.split('-->')
    const endRaw = endAndSettingsRaw?.trim().split(/\s+/)[0]
    const start = parseVttTimestamp(startRaw)
    const end = parseVttTimestamp(endRaw || '')
    const text = lines.slice(timingLineIndex + 1).join('\n').trim()
    if (!Number.isFinite(start) || !Number.isFinite(end) || !text) continue
    const adjustedStart = start - offset + delay
    const adjustedEnd = end - offset + delay
    if (adjustedEnd <= 0) continue

    try {
      const Cue = (window as unknown as Record<string, unknown>).VTTCue as typeof VTTCue || window.TextTrackCue
      track.addCue(new Cue(Math.max(0, adjustedStart), adjustedEnd, text))
    } catch {
      // Skip malformed cues instead of failing the whole subtitle track.
    }
  }

  track.mode = 'showing'
}

function formatVttTimestamp(seconds: number) {
  const safe = Math.max(0, seconds)
  const h = Math.floor(safe / 3600)
  const m = Math.floor((safe % 3600) / 60)
  const s = Math.floor(safe % 60)
  const ms = Math.floor((safe - Math.floor(safe)) * 1000)
  return `${String(h).padStart(2, '0')}:${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}.${String(ms).padStart(3, '0')}`
}

export function shiftVttText(vttText: string, offsetSeconds = 0, delaySeconds = 0) {
  const offset = Number.isFinite(offsetSeconds) && offsetSeconds > 0 ? offsetSeconds : 0
  const delay = Number.isFinite(delaySeconds) ? delaySeconds : 0
  const normalized = vttText.replace(/\r\n/g, '\n').replace(/\r/g, '\n').replace(/^\uFEFF/, '')
  const blocks = normalized.split(/\n{2,}/)
  const shifted: string[] = ['WEBVTT']

  for (const rawBlock of blocks) {
    const lines = rawBlock.trim().split('\n').filter(Boolean)
    if (lines.length === 0) continue
    const first = lines[0].trim()
    if (first === 'WEBVTT' || first.startsWith('NOTE') || first.startsWith('STYLE') || first.startsWith('REGION')) continue

    const timingLineIndex = lines.findIndex((line) => line.includes('-->'))
    if (timingLineIndex < 0) continue

    const timing = lines[timingLineIndex]
    const [startRaw, endAndSettingsRaw] = timing.split('-->')
    const endParts = (endAndSettingsRaw || '').trim().split(/\s+/)
    const endRaw = endParts[0]
    const settings = endParts.slice(1).join(' ')
    const start = parseVttTimestamp(startRaw)
    const end = parseVttTimestamp(endRaw || '')
    if (!Number.isFinite(start) || !Number.isFinite(end)) continue

    const adjustedStart = start - offset + delay
    const adjustedEnd = end - offset + delay
    if (adjustedEnd <= 0) continue

    const nextLines = [...lines]
    nextLines[timingLineIndex] = `${formatVttTimestamp(adjustedStart)} --> ${formatVttTimestamp(adjustedEnd)}${settings ? ` ${settings}` : ''}`
    shifted.push(nextLines.join('\n'))
  }

  return `${shifted.join('\n\n')}\n`
}

function srtToVtt(text: string) {
  const utils = (Artplayer as unknown as { utils?: { srtToVtt?: (value: string) => string } }).utils
  if (utils?.srtToVtt) return utils.srtToVtt(text)
  return `WEBVTT\n\n${text.replace(/\r\n/g, '\n').replace(/\r/g, '\n').replace(/(\d{2}:\d{2}:\d{2}),(\d{3})/g, '$1.$2')}`
}

function assToVtt(text: string) {
  const utils = (Artplayer as unknown as { utils?: { assToVtt?: (value: string) => string } }).utils
  if (utils?.assToVtt) return utils.assToVtt(text)
  return 'WEBVTT\n\n'
}

export function subtitleTextToVtt(text: string, filename: string) {
  const ext = filename.toLowerCase().split('.').pop() || 'vtt'
  if (ext === 'vtt') return text.trimStart().startsWith('WEBVTT') ? text : `WEBVTT\n\n${text}`
  if (ext === 'srt') return srtToVtt(text)
  if (ext === 'ass' || ext === 'ssa') return assToVtt(text)
  throw new Error('Unsupported subtitle file')
}

export function decodeSubtitleBuffer(buffer: ArrayBuffer) {
  const bytes = new Uint8Array(buffer)
  if (bytes[0] === 0xef && bytes[1] === 0xbb && bytes[2] === 0xbf) {
    return new TextDecoder('utf-8').decode(bytes.subarray(3))
  }
  if ((bytes[0] === 0xff && bytes[1] === 0xfe) || (bytes[0] === 0xfe && bytes[1] === 0xff)) {
    return new TextDecoder('utf-16').decode(bytes)
  }
  const utf8 = new TextDecoder('utf-8').decode(bytes)
  if (!utf8.includes('\uFFFD')) return utf8
  try {
    return new TextDecoder('gb18030').decode(bytes)
  } catch {
    return utf8
  }
}

export function stopVideoElement(video?: HTMLVideoElement | null) {
  if (!video) return
  try {
    video.pause()
    video.muted = true
    video.src = ''
    video.srcObject = null
    video.removeAttribute('src')
    video.querySelectorAll('source, track').forEach((node) => node.remove())
    video.load()
  } catch {
    // Browser cleanup can fail while the element is already being removed.
  }
}

export function destroyPlayerResources(
  art?: ArtplayerInstance | null,
  video?: HTMLVideoElement | null,
  hls?: Hls | null,
) {
  if (hls) {
    try { hls.destroy() } catch { /* ignore cleanup races */ }
  }
  stopVideoElement(art?.video || video)
  if (art) {
    try { art.destroy(false) } catch { /* ignore cleanup races */ }
  }
}

function pathBasename(path?: string | null) {
  const raw = (path || '').trim()
  if (!raw || raw.startsWith('embedded://')) return ''
  const withoutQuery = raw.split('?')[0].split('#')[0]
  const name = withoutQuery.split(/[\\/]/).filter(Boolean).pop() || ''
  try {
    return decodeURIComponent(name)
  } catch {
    return name
  }
}

export function episodeFileLabel(file?: { file_name?: string | null; episode_title?: string | null; season_number?: number | null; episode_number?: number | null; episode_number_end?: number | null } | null) {
  if (!file) return ''
  const name = file.episode_title?.trim() || file.file_name || 'Episode'
  const stem = name.replace(/\.[^.\\/]+$/, '')
  const season = file.season_number ?? null
  const episode = file.episode_number ?? null
  const episodeEnd = file.episode_number_end ?? null
  if (!season && !episode) return name
  const seasonPart = `S${String(season || 1).padStart(2, '0')}`
  const episodePart = episode
    ? episodeEnd && episodeEnd !== episode
      ? `E${String(episode).padStart(2, '0')}-E${String(episodeEnd).padStart(2, '0')}`
      : `E${String(episode).padStart(2, '0')}`
    : ''
  return `${seasonPart}${episodePart} - ${stem}`
}

export function sourceFileLabel(file?: { file_name?: string | null; file_path?: string | null; id?: number | null } | null, index = 0) {
  if (!file) return sourceShortLabel(index)
  const fileName = file.file_name?.trim() || pathBasename(file.file_path)
  if (fileName) return fileName
  return file.id ? `文件 ${file.id}` : sourceShortLabel(index)
}

export function escapeHtml(value: string) {
  return value
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;')
}

export function sourceShortLabel(index: number) {
  return `源 ${index + 1}`
}

export function subtitleDisplayName(sub: PlayerSubtitleTrack | SubtitleTrack | null | undefined, index = 0) {
  if (!sub) return `Subtitle ${index + 1}`
  const filename = pathBasename(sub.file_path)
  if (filename) return filename

  const raw = (sub.label || '').trim()
  const filePart = raw.split(' - ').reverse().find((part) => /\.(srt|ass|ssa|vtt|sub)$/i.test(part.trim()))
  if (filePart) return filePart.trim()

  const cleaned = raw
    .replace(/^(External|Embedded)\s*-\s*#\d+\s*-\s*/i, '')
    .replace(/^#\d+\s*-\s*/i, '')
    .trim()
  if (cleaned) return cleaned

  return sub.language && sub.language !== 'und' ? sub.language : `Subtitle ${index + 1}`
}
