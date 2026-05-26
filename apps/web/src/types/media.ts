export interface User {
  id: number
  username: string
  role: 'admin' | 'user'
  is_active: boolean
  created_at: string
}

export type MediaKind = 'movie' | 'tv'

export interface MediaLibrary {
  id: number
  name: string
  type: MediaKind
  path: string
  source: 'local' | 'webdav'
  webdav_config_id: number | null
  created_at: string
}

export interface MediaFile {
  id: number
  media_item_id: number
  file_path: string
  file_name: string
  file_size: number
  duration: number | null
  season_number?: number | null
  episode_number?: number | null
  episode_number_end?: number | null
  episode_title?: string | null
  season_title?: string | null
  created_at: string
}

export interface Subtitle {
  id: number
  media_item_id: number
  language: string
  label: string
  file_path: string
  source: 'embedded' | 'external' | 'local' | 'webdav' | 'opensubtitles'
  content_url?: string
  file_id?: number
  stream_index?: number
  codec?: string | null
  is_external?: boolean
  is_default?: boolean
  is_forced?: boolean
  delivery_method?: 'external_vtt' | 'extract_vtt' | 'ass_browser' | 'burn_in' | 'unsupported' | string
  can_switch_live?: boolean
  playable?: boolean
  reason?: string | null
  extraction_status?: 'idle' | 'queued' | 'running' | 'ready' | 'error' | string
}

export interface WatchProgress {
  id: number
  user_id: number
  media_item_id: number
  file_id?: number | null
  position_seconds: number
  duration_seconds: number
  is_finished: boolean
  updated_at: string
}

export interface CastMember {
  name: string
  character: string
  profile_path: string | null
}

export interface CrewMember {
  name: string
  job: string
  profile_path: string | null
}

export interface MediaItem {
  id: number
  library_id: number
  tmdb_id: string | null
  type: MediaKind
  title: string
  normalized_title?: string | null
  series_root_path?: string | null
  release_year?: number | null
  original_title: string | null
  overview: string | null
  poster_path: string | null
  backdrop_path: string | null
  vote_average: number
  vote_count: number
  release_date: string | null
  runtime: number | null
  genres: string | null
  cast_data: CastMember[] | null
  crew_data: CrewMember[] | null
  status: 'pending' | 'scraped' | 'failed'
  scraped_at?: string | null
  created_at: string
  updated_at: string
  first_file_name?: string | null
  display_title?: string | null
  progress?: WatchProgress | null
  is_favorite?: boolean
}

export interface MediaItemDetail extends MediaItem {
  files: MediaFile[]
  subtitles: Subtitle[]
  progress: WatchProgress | null
}

export interface MediaListResponse {
  items: MediaItem[]
  total: number
  page: number
  page_size: number
}

export interface WebDAVConfig {
  id: number
  name: string
  url: string
  username: string
  path_prefix: string | null
  is_connected: boolean
  created_at: string
}

export interface WebDAVTestResult {
  success: boolean
  message: string
  files_count: number
}

export interface WebDAVEntry {
  name: string
  path: string
  is_dir: boolean
  size: number
}

export interface WebDAVBrowseResult {
  current_path: string
  parent_path: string | null
  entries: WebDAVEntry[]
  directories: WebDAVEntry[]
}

export interface ScrapeTask {
  id: number
  type: 'scan' | 'library' | 'media'
  target_id: number | null
  status: 'pending' | 'running' | 'cancelling' | 'cancelled' | 'completed' | 'failed'
  progress: number
  total_items: number
  completed_items: number
  error_message: string | null
  created_at: string
  updated_at?: string | null
  finished_at: string | null
}

export interface SystemSetting {
  key: string
  value: string
}

export interface LoginRequest {
  username: string
  password: string
}

export interface TokenResponse {
  access_token: string
  token_type: string
  user: User
}

export interface UserCreate {
  username: string
  password: string
  role?: 'admin' | 'user'
}

export interface UserUpdate {
  username?: string
  password?: string
  role?: 'admin' | 'user'
  is_active?: boolean
}

export interface LibraryCreate {
  name: string
  type: MediaKind
  path: string
  source?: 'local' | 'webdav'
  webdav_config_id?: number
}

export interface LibraryUpdate {
  name?: string
  type?: MediaKind
  path?: string
  source?: 'local' | 'webdav'
  webdav_config_id?: number
}

export interface WebDAVConfigCreate {
  name: string
  url: string
  username: string
  password: string
  path_prefix?: string
}

export interface WebDAVConfigUpdate {
  name?: string
  url?: string
  username?: string
  password?: string
  path_prefix?: string
}

export interface WatchProgressUpdate {
  file_id?: number | null
  position_seconds: number
  duration_seconds: number
  is_finished: boolean
}

export interface SearchFilters {
  type?: MediaKind
  page?: number
  page_size?: number
  library_id?: number
  genre?: string
  q?: string
  year?: number
  sort_by?: string
  sort_order?: 'asc' | 'desc'
}

export interface SubtitleSearchRequest {
  title: string
  year?: string | null
  language: string
  provider?: string
}

export interface SubtitleDownloadRequest {
  provider?: string
  file_id?: number
  url?: string | null
  media_item_id?: number
  language: string
  file_name?: string | null
}

export const TMDB_IMAGE_BASE = 'https://image.tmdb.org/t/p'

let _posterVersion = 0
export function bumpPosterVersion() { _posterVersion++ }

export function posterUrl(path: string | null, size: 'w185' | 'w342' | 'w500' = 'w342'): string {
  if (!path) return ''
  if (path.startsWith('posters/')) return `/posters/${path.replace('posters/', '')}`
  if (path.startsWith('/')) return `${TMDB_IMAGE_BASE}/${size}${path}`
  if (/^[A-Z]:[\\/]/.test(path)) {
    const filename = path.split('\\').pop()?.split('/').pop() || ''
    return filename ? `/posters/${filename}` : ''
  }
  return `${TMDB_IMAGE_BASE}/${size}/${path}`
}

export function backdropUrl(path: string | null, size: 'w780' | 'w1280' | 'original' = 'w1280'): string {
  if (!path) return ''
  if (path.startsWith('posters/')) return `/posters/${path.replace('posters/', '')}`
  if (path.startsWith('/')) return `${TMDB_IMAGE_BASE}/${size}${path}`
  if (/^[A-Z]:[\\/]/.test(path)) {
    const filename = path.split('\\').pop()?.split('/').pop() || ''
    return filename ? `/posters/${filename}` : ''
  }
  return `${TMDB_IMAGE_BASE}/${size}/${path}`
}

export function formatRuntime(minutes: number | null): string {
  if (!minutes) return ''
  const h = Math.floor(minutes / 60)
  const m = minutes % 60
  return h > 0 ? `${h} 小时 ${m} 分钟` : `${m} 分钟`
}

export function formatYear(date: string | null): string {
  if (!date) return ''
  return date.split('-')[0]
}
