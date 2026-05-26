import { useState } from 'react'
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import {
  ArrowLeft, FolderOpen, X, RefreshCw,
  FolderPlus, Loader2,
} from 'lucide-react'
import {
  browseWebDAV, createLibrary,
} from '@/api/endpoints'
import type { WebDAVEntry, LibraryCreate } from '@/types/media'
import { formatFileSize } from '@/utils/format'

interface WebDAVBrowserProps {
  configId: number
  onClose: () => void
  onSelect?: (path: string) => void
}

export function WebDAVBrowser({ configId, onClose, onSelect }: WebDAVBrowserProps) {
  const queryClient = useQueryClient()
  const [currentPath, setCurrentPath] = useState('/')
  const [selectedPath, setSelectedPath] = useState<string | null>(null)
  const [creatingLib, setCreatingLib] = useState(false)

  const { data, isLoading, refetch } = useQuery({
    queryKey: ['webdav-browse', configId, currentPath],
    queryFn: () => browseWebDAV(configId, currentPath),
    enabled: true,
  })

  const createLibMutation = useMutation({
    mutationFn: (libData: LibraryCreate) => createLibrary(libData),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['libraries'] }),
  })

  const handleCreateLibrary = async () => {
    if (!selectedPath) return
    setCreatingLib(true)
    const dirName = selectedPath.replace(/\/$/, '').split('/').pop() || selectedPath
    try {
      await createLibMutation.mutateAsync({
        name: dirName,
        type: 'movie',
        path: selectedPath,
        source: 'webdav',
        webdav_config_id: configId,
      })
      onClose()
    } catch {
      // error handled by mutation
    } finally {
      setCreatingLib(false)
    }
  }

  const navigateTo = (path: string) => {
    setCurrentPath(path)
    setSelectedPath(null)
  }

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 backdrop-blur-sm" onClick={onClose}>
      <div className="mx-3 w-[calc(100vw-24px)] max-h-[85vh] overflow-y-auto rounded-xl bg-bg ring-1 ring-white/10 shadow-2xl sm:mx-0 sm:w-full sm:max-w-lg sm:max-h-none sm:overflow-visible" onClick={(e) => e.stopPropagation()}>
        <div className="flex items-center justify-between px-5 py-4 border-b border-border">
          <div className="flex items-center gap-3">
            <button onClick={onClose} className="text-fg-secondary hover:text-fg transition-colors">
              <X className="h-5 w-5" />
            </button>
            <h3 className="text-base font-semibold text-fg">浏览目录</h3>
          </div>
          <button onClick={() => refetch()} className="text-fg-secondary hover:text-fg transition-colors">
            <RefreshCw className="h-4 w-4" />
          </button>
        </div>

        <div className="flex items-center gap-1.5 px-5 py-3 border-b border-border overflow-x-auto text-sm">
          <button onClick={() => navigateTo('/')} className="text-fg-secondary hover:text-accent transition-colors shrink-0">
            根目录
          </button>
          {currentPath.split('/').filter(Boolean).map((seg, i, arr) => (
            <span key={i} className="flex items-center gap-1.5 shrink-0">
              <span className="text-muted">/</span>
              <button
                onClick={() => navigateTo('/' + arr.slice(0, i + 1).join('/'))}
                className="text-fg-secondary hover:text-accent transition-colors"
              >
                {seg}
              </button>
            </span>
          ))}
        </div>

        <div className="px-2 py-2 max-h-80 overflow-y-auto">
          {isLoading ? (
            <div className="flex justify-center py-8">
              <Loader2 className="h-6 w-6 animate-spin text-accent" />
            </div>
          ) : (
            <>
              {data?.parent_path !== null && data?.parent_path !== undefined && (
                <button
                  onClick={() => navigateTo(data.parent_path!)}
                  className="flex items-center gap-3 w-full rounded-lg px-3 py-2.5 text-sm text-fg-secondary hover:bg-white/5 transition-colors"
                >
                  <ArrowLeft className="h-4 w-4" />
                  返回上级目录
                </button>
              )}
              {data?.directories.map((entry: WebDAVEntry) => (
                <div
                  key={entry.path}
                  className={`flex items-center justify-between rounded-lg px-3 py-2.5 text-sm cursor-pointer transition-colors ${
                    selectedPath === entry.path ? 'bg-accent/10 ring-1 ring-accent/30' : 'hover:bg-white/5'
                  }`}
                >
                  <button
                    onClick={() => setSelectedPath(selectedPath === entry.path ? null : entry.path)}
                    className="flex items-center gap-3 flex-1 text-left"
                  >
                    <FolderOpen className="h-4 w-4 text-accent shrink-0" />
                    <span className="text-fg">{entry.name}</span>
                  </button>
                  <button
                    onClick={() => navigateTo(entry.path)}
                    className="text-xs text-accent hover:opacity-75 transition-colors shrink-0 ml-2"
                  >
                    进入
                  </button>
                </div>
              ))}
              {data?.entries.filter((e: WebDAVEntry) => !e.is_dir).map((entry: WebDAVEntry) => (
                <div key={entry.path} className="flex items-center gap-3 rounded-lg px-3 py-2 text-sm text-muted">
                  <span className="w-4 shrink-0" />
                  <span>{entry.name}</span>
                  <span className="ml-auto text-xs">{formatFileSize(entry.size)}</span>
                </div>
              ))}
              {data?.directories.length === 0 && data?.entries.length === 0 && (
                <p className="text-sm text-muted text-center py-8">此目录为空</p>
              )}
            </>
          )}
        </div>

        <div className="flex items-center justify-between px-5 py-4 border-t border-border">
          <div className="text-xs text-muted">
            {selectedPath ? (
              <span>已选择: <span className="text-accent">{selectedPath}</span></span>
            ) : (
              <span>点击目录选择</span>
            )}
          </div>
          <button
            onClick={() => {
              if (onSelect && selectedPath) {
                onSelect(selectedPath)
              } else {
                handleCreateLibrary()
              }
            }}
            disabled={!selectedPath || creatingLib}
            className="flex items-center gap-2 rounded-sm bg-accent px-4 py-2.5 text-sm font-medium text-white hover:brightness-110 transition-all disabled:opacity-40 disabled:cursor-not-allowed"
          >
            {creatingLib ? (
              <Loader2 className="h-4 w-4 animate-spin" />
            ) : (
              <FolderPlus className="h-4 w-4" />
            )}
            {creatingLib ? '创建中...' : onSelect ? '选择此目录' : '创建媒体库'}
          </button>
        </div>
      </div>
    </div>
  )
}
