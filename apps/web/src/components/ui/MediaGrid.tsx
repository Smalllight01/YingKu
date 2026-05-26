import { Loader2 } from 'lucide-react'
import type { MediaItem } from '@/types/media'
import PosterCard from './PosterCard'

interface MediaGridProps {
  items: MediaItem[]
  isLoading?: boolean
  isEmpty?: boolean
  emptyMessage?: string
  aspect?: 'poster' | 'backdrop'
}

export default function MediaGrid({
  items,
  isLoading,
  isEmpty,
  emptyMessage = '暂无内容',
  aspect = 'poster',
}: MediaGridProps) {
  if (isLoading) {
    return (
      <div className="flex items-center justify-center py-20">
        <Loader2 className="h-8 w-8 animate-spin text-accent" />
      </div>
    )
  }

  if (isEmpty || items.length === 0) {
    return (
      <div className="flex flex-col items-center justify-center py-20 text-muted">
        <p className="text-lg">{emptyMessage}</p>
      </div>
    )
  }

  return (
    <div className="grid grid-cols-2 gap-5 sm:grid-cols-3 md:grid-cols-4 lg:grid-cols-5 xl:grid-cols-6">
      {items.map((item) => (
        <PosterCard key={item.id} item={item} aspect={aspect} />
      ))}
    </div>
  )
}
