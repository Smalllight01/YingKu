import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import {
  ArrowLeft, FolderOpen, Loader2,
} from 'lucide-react'
import {
  browseWebDAV,
} from '@/api/endpoints'
import type { WebDAVEntry } from '@/types/media'

interface InlineWebDAVBrowserProps {
  configId: number
  selectedPath: string
  onSelect: (path: string) => void
}

export function InlineWebDAVBrowser({ configId, selectedPath, onSelect }: InlineWebDAVBrowserProps) {
  const [currentPath, setCurrentPath] = useState('/')

  const { data, isLoading } = useQuery({
    queryKey: ['webdav-browse', configId, currentPath],
    queryFn: () => browseWebDAV(configId, currentPath),
  })

  return (
    <div className="rounded-md border border-border bg-surface p-3">
      <div className="flex items-center gap-1.5 mb-2 text-sm flex-wrap">
        <button onClick={() => setCurrentPath('/')} className="text-accent hover:underline">根目录</button>
        {currentPath.split('/').filter(Boolean).map((seg, i, arr) => (
          <span key={i} className="text-muted">
            <span className="mx-0.5">/</span>
            <button onClick={() => setCurrentPath('/' + arr.slice(0, i + 1).join('/'))} className="text-fg-secondary hover:text-accent">{seg}</button>
          </span>
        ))}
      </div>

      {isLoading ? (
        <Loader2 className="h-5 w-5 animate-spin text-accent my-4" />
      ) : (
        <div className="max-h-48 overflow-y-auto space-y-0.5">
          {data?.parent_path !== null && data?.parent_path !== undefined && (
            <button onClick={() => setCurrentPath(data.parent_path!)} className="flex items-center gap-2 w-full rounded px-2 py-1 text-sm text-fg-secondary hover:bg-white/5">
              <ArrowLeft className="h-3.5 w-3.5" /> 返回上级
            </button>
          )}
          {data?.directories.map((entry: WebDAVEntry) => (
            <div key={entry.path} className={`flex items-center justify-between rounded px-2 py-1.5 text-sm ${
              selectedPath === entry.path ? 'bg-accent/15 ring-1 ring-accent/30' : 'hover:bg-white/5'
            }`}>
              <span className="flex items-center gap-2 text-fg">
                <FolderOpen className="h-3.5 w-3.5 text-accent shrink-0" />
                {entry.name}
              </span>
              <div className="flex items-center gap-1.5 shrink-0">
                <button onClick={() => setCurrentPath(entry.path)} className="text-xs text-accent hover:opacity-75">进入</button>
                <button onClick={() => onSelect(entry.path)} className={`text-xs rounded px-2 py-0.5 ${selectedPath === entry.path ? 'bg-accent text-white' : 'bg-white/10 text-fg hover:bg-white/20'}`}>
                  {selectedPath === entry.path ? '已选' : '选择'}
                </button>
              </div>
            </div>
          ))}
        </div>
      )}

      {selectedPath && (
        <div className="mt-2 pt-2 border-t border-border text-xs text-accent">
          已选目录：{selectedPath}
        </div>
      )}
    </div>
  )
}
