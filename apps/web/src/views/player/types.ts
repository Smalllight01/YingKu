import type Artplayer from 'artplayer'
import type { Subtitle } from '@/types/media'

export type SubtitleTrack = Subtitle & {
  stream_index?: number
  codec?: string | null
}

export type PlayerSubtitleTrack = Omit<Partial<SubtitleTrack>, 'id' | 'label' | 'language' | 'source'> & {
  id: number | string
  label: string
  language: string
  source: Subtitle['source'] | 'upload' | 'online'
  content_url?: string
  text?: string
  provider?: string
  online_file_id?: number
  release_name?: string | null
}

export type ArtplayerInstance = InstanceType<typeof Artplayer>

export type PlayerSourceFile = {
  id: number
  label: string
  fullLabel?: string
  fmt?: string
}

export type PlayerSubtitleMenuState = {
  options: PlayerSubtitleTrack[]
  activeSubtitle: string
  activeSubtitleLabel: string
  subtitleDelay: number
  subtitleLoading: boolean
  subtitleSearchLoading: boolean
  subtitleError: string | null
  selectSubtitle: (value: string) => void
  uploadSubtitle: () => void
  searchOnlineSubtitles: () => Promise<string>
  setSubtitleDelay: (value: number) => void
}
