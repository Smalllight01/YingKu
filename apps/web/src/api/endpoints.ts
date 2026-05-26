import { get, post, put, del } from './client'
import type {
  MediaItem,
  MediaItemDetail,
  MediaListResponse,
  MediaLibrary,
  LibraryCreate,
  LibraryUpdate,
  User,
  UserCreate,
  UserUpdate,
  WebDAVConfig,
  WebDAVConfigCreate,
  WebDAVConfigUpdate,
  WebDAVTestResult,
  WebDAVBrowseResult,
  ScrapeTask,
  SystemSetting,
  Subtitle,
  WatchProgressUpdate,
  SubtitleSearchRequest,
  SubtitleDownloadRequest,
  SearchFilters,
  MediaKind,
} from '@/types/media'
import type { BrowserCaps } from '@/utils/browserCapabilities'

// Media
export function getMediaList(filters: SearchFilters = {}): Promise<MediaListResponse> {
  return get<MediaListResponse>('/media', filters as Record<string, string | number | undefined>)
}

export function getMediaDetail(id: number): Promise<MediaItemDetail> {
  return get<MediaItemDetail>(`/media/${id}`)
}

export function getContinueWatching(): Promise<MediaItem[]> {
  return get<MediaItem[]>('/media/continue')
}

export function getRecentMedia(): Promise<MediaItem[]> {
  return get<MediaItem[]>('/media/recent')
}

export function getFavoriteMedia(): Promise<MediaItem[]> {
  return get<MediaItem[]>('/media/favorites')
}

export function addFavorite(mediaId: number): Promise<{ is_favorite: boolean }> {
  return post<{ is_favorite: boolean }>(`/media/${mediaId}/favorite`)
}

export function removeFavorite(mediaId: number): Promise<{ is_favorite: boolean }> {
  return del<{ is_favorite: boolean }>(`/media/${mediaId}/favorite`)
}

export function scanMedia(libraryId: number): Promise<{ message: string; task_id: number }> {
  return post<{ message: string; task_id: number }>('/media/scan', { library_id: libraryId })
}

// Streaming
export function getStreamUrl(id: number, fileId?: number): string {
  const parts: string[] = []
  if (fileId) parts.push(`file_id=${fileId}`)
  const params = parts.length > 0 ? `?${parts.join('&')}` : ''
  return `/api/stream/${id}/master.m3u8${params}`
}

export function getDirectFileUrl(id: number, fileId?: number): string {
  const parts: string[] = []
  if (fileId) parts.push(`file_id=${fileId}`)
  const params = parts.length > 0 ? `?${parts.join('&')}` : ''
  return `/api/stream/${id}/file${params}`
}

export interface PlayUrlFile {
  file_id: number
  url: string
  transcode_url: string
  file_name: string | null
  resolution: string | null
  codec: string | null
  needs_transcode: boolean
  force_video: boolean
  transcode_mode: 'direct' | 'audio' | 'video'
  duration: number | null
  season_number?: number | null
  episode_number?: number | null
  episode_number_end?: number | null
  episode_title?: string | null
  season_title?: string | null
}

export interface PlayUrlsResponse {
  files: PlayUrlFile[]
}

export interface PlaybackInfoFile {
  id: number
  file_id: number
  media_item_id: number
  file_path: string
  file_name: string | null
  file_size: number | null
  duration: number | null
  season_number?: number | null
  episode_number?: number | null
  episode_number_end?: number | null
  episode_title?: string | null
  season_title?: string | null
  video_streams: unknown[]
  audio_streams: unknown[]
  subtitle_streams: Subtitle[]
}

export interface PlaybackInfoResponse {
  media_id: number
  default_file_id: number | null
  default_audio_stream_index: number | null
  default_subtitle_stream_index: number | null
  files: PlaybackInfoFile[]
  subtitle_streams: Subtitle[]
}

function capsToParams(caps: BrowserCaps | null): Record<string, string> {
  if (!caps) return {}
  const out: Record<string, string> = {}
  for (const k of Object.keys(caps) as (keyof BrowserCaps)[]) {
    out[k] = caps[k] ? '1' : '0'
  }
  return out
}

export async function getPlayUrls(mediaId: number, caps?: BrowserCaps | null, fileId?: number): Promise<PlayUrlsResponse> {
  const params = capsToParams(caps ?? null)
  if (fileId) params.file_id = String(fileId)
  return get<PlayUrlsResponse>(`/media/${mediaId}/play-urls`, params)
}

export async function getPlaybackInfo(mediaId: number): Promise<PlaybackInfoResponse> {
  return get<PlaybackInfoResponse>(`/media/${mediaId}/playback-info`)
}

export interface SubtitleExtractionStatus {
  status: 'idle' | 'queued' | 'running' | 'ready' | 'error' | string
  ready: boolean
  detail?: string | null
  media_id: number
  file_id: number
  stream_index: number
  content_url?: string
}

export interface SubtitleSearchResult {
  provider: 'opensubtitles' | string
  file_id?: number
  title: string
  language?: string | null
  downloads?: number | null
  hearing_impaired?: boolean
  download_url?: string | null
  release_name?: string | null
}

export interface SubtitleDownloadResponse {
  label: string
  language: string
  content: string
}

// Progress
export function getProgress(mediaId: number, fileId?: number): Promise<WatchProgressUpdate & { position_seconds: number; duration_seconds: number; is_finished: boolean }> {
  const params = fileId ? { file_id: String(fileId) } : undefined
  return get(`/progress/${mediaId}`, params)
}

export function updateProgress(mediaId: number, data: WatchProgressUpdate, fileId?: number): Promise<void> {
  return put<void>(`/progress/${mediaId}`, fileId ? { ...data, file_id: fileId } : data)
}

// Subtitles
export function getSubtitles(mediaId: number): Promise<Subtitle[]> {
  return get<Subtitle[]>(`/subtitles/${mediaId}`)
}

export function prepareSubtitle(mediaId: number, fileId: number, streamIndex: number): Promise<SubtitleExtractionStatus> {
  return post<SubtitleExtractionStatus>(`/subtitles/${mediaId}/${fileId}/${streamIndex}/prepare`)
}

export function getSubtitleStatus(mediaId: number, fileId: number, streamIndex: number): Promise<SubtitleExtractionStatus> {
  return get<SubtitleExtractionStatus>(`/subtitles/${mediaId}/${fileId}/${streamIndex}/status`)
}

export function searchSubtitles(data: SubtitleSearchRequest): Promise<SubtitleSearchResult[]> {
  return post<SubtitleSearchResult[]>('/subtitles/search-online', data)
}

export function searchOnlineSubtitles(data: SubtitleSearchRequest): Promise<SubtitleSearchResult[]> {
  return post<SubtitleSearchResult[]>('/subtitles/search-online', data)
}

export function downloadSubtitle(data: SubtitleDownloadRequest): Promise<SubtitleDownloadResponse> {
  return post<SubtitleDownloadResponse>('/subtitles/download-online', data)
}

// Libraries
export function getLibraries(): Promise<MediaLibrary[]> {
  return get<MediaLibrary[]>('/libraries')
}

export function createLibrary(data: LibraryCreate): Promise<MediaLibrary> {
  return post<MediaLibrary>('/libraries', data)
}

export function updateLibrary(id: number, data: LibraryUpdate): Promise<MediaLibrary> {
  return put<MediaLibrary>(`/libraries/${id}`, data)
}

export function deleteLibrary(id: number): Promise<void> {
  return del(`/libraries/${id}`)
}

// Users
export function getUsers(): Promise<User[]> {
  return get<User[]>('/users')
}

export function createUser(data: UserCreate): Promise<User> {
  return post<User>('/users', data)
}

export function updateUser(id: number, data: UserUpdate): Promise<User> {
  return put<User>(`/users/${id}`, data)
}

export function deleteUser(id: number): Promise<void> {
  return del(`/users/${id}`)
}

// WebDAV
export function getWebDAVConfigs(): Promise<WebDAVConfig[]> {
  return get<WebDAVConfig[]>('/webdav')
}

export function createWebDAVConfig(data: WebDAVConfigCreate): Promise<WebDAVConfig> {
  return post<WebDAVConfig>('/webdav', data)
}

export function updateWebDAVConfig(id: number, data: WebDAVConfigUpdate): Promise<WebDAVConfig> {
  return put<WebDAVConfig>(`/webdav/${id}`, data)
}

export function deleteWebDAVConfig(id: number): Promise<void> {
  return del(`/webdav/${id}`)
}

export function testWebDAVConnection(data: { url: string; username: string; password: string }): Promise<WebDAVTestResult> {
  return post<WebDAVTestResult>('/webdav/test', data)
}

export function testWebDAVConfigById(configId: number): Promise<WebDAVTestResult> {
  return post<WebDAVTestResult>(`/webdav/test/${configId}`)
}

export function browseWebDAV(configId: number, path: string = '/'): Promise<WebDAVBrowseResult> {
  return get<WebDAVBrowseResult>(`/webdav/${configId}/browse`, { path })
}

// Scraping
export function getScrapeTasks(): Promise<ScrapeTask[]> {
  return get<ScrapeTask[]>('/scraping/tasks')
}

export function triggerScrape(data: { type: 'scan' | 'library' | 'media'; target_id: number }): Promise<ScrapeTask> {
  return post<ScrapeTask>('/scraping/trigger', data)
}

export function cancelScrapeTask(taskId: number): Promise<ScrapeTask> {
  return post<ScrapeTask>(`/scraping/tasks/${taskId}/cancel`)
}

export function deleteScrapeTask(taskId: number): Promise<void> {
  return del<void>(`/scraping/tasks/${taskId}`)
}

// Settings
export function getSettings(): Promise<SystemSetting[]> {
  return get<SystemSetting[]>('/settings')
}

export function updateSettings(data: Record<string, string>): Promise<void> {
  return put<void>('/settings', data)
}

// Search
export function searchMedia(query: string, filters: { type?: MediaKind; year?: string; genre?: string; page_size?: number } = {}): Promise<MediaListResponse> {
  return get<MediaListResponse>('/search', { q: query, ...filters })
}

export async function search(query: string, filters: { type?: MediaKind; year?: string; genre?: string } = {}): Promise<MediaItem[]> {
  const result = await searchMedia(query, filters)
  return result.items
}
