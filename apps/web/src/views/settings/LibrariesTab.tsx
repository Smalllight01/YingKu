import type { FormEvent } from "react"
import { useState } from "react"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { FolderSync, HardDrive, Loader2, Plus, Trash2 } from "lucide-react"

import { createLibrary, deleteLibrary, getLibraries, getScrapeTasks, getWebDAVConfigs, scanMedia } from "@/api/endpoints"
import { InlineWebDAVBrowser } from "@/components/media/InlineWebDAVBrowser"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { TemplateSelect } from "@/components/ui/TemplateSelect"
import type { LibraryCreate, MediaKind, ScrapeTask } from "@/types/media"

const libraryTypeLabel: Record<MediaKind, string> = {
  movie: "电影",
  tv: "剧集",
}

const libraryTypeOptions = [
  { value: "movie", label: "电影" },
  { value: "tv", label: "剧集" },
]

const sourceOptions = [
  { value: "local", label: "本地" },
  { value: "webdav", label: "WebDAV" },
]

export function LibrariesTab() {
  const queryClient = useQueryClient()
  const { data: libraries, isLoading } = useQuery({
    queryKey: ["libraries"],
    queryFn: getLibraries,
  })

  const { data: tasks } = useQuery({
    queryKey: ["scrape-tasks"],
    queryFn: getScrapeTasks,
    refetchInterval: (query) => {
      const taskData = query.state.data as ScrapeTask[] | undefined
      return taskData?.some((task) => ["running", "pending", "cancelling"].includes(task.status)) ? 2000 : false
    },
  })

  const { data: webdavConfigs } = useQuery({
    queryKey: ["webdav-configs"],
    queryFn: getWebDAVConfigs,
  })

  const createMutation = useMutation({
    mutationFn: (data: LibraryCreate) => createLibrary(data),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["libraries"] }),
  })

  const deleteMutation = useMutation({
    mutationFn: (id: number) => deleteLibrary(id),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["libraries"] }),
  })

  const scanMutation = useMutation({
    mutationFn: (libraryId: number) => scanMedia(libraryId),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["scrape-tasks"] }),
  })

  const [name, setName] = useState("")
  const [libType, setLibType] = useState<MediaKind>("movie")
  const [source, setSource] = useState<"local" | "webdav">("local")
  const [path, setPath] = useState("")
  const [webdavId, setWebdavId] = useState<number | null>(null)

  const handleCreate = (event: FormEvent) => {
    event.preventDefault()
    if (!name.trim()) return
    if (source === "local" && !path.trim()) return
    if (source === "webdav" && !webdavId) return

    createMutation.mutate({
      name: name.trim(),
      type: libType,
      path: path.trim() || "/",
      source,
      webdav_config_id: source === "webdav" ? (webdavId ?? undefined) : undefined,
    })
    setName("")
    setPath("")
    setWebdavId(null)
    setSource("local")
  }

  const getRunningTask = (libraryId: number): ScrapeTask | undefined => {
    return tasks?.find(
      (task) =>
        task.target_id === libraryId &&
        (task.type === "library" || task.type === "scan") &&
        ["running", "pending", "cancelling"].includes(task.status),
    )
  }

  const webdavOptions = [
    { value: "", label: "选择 WebDAV 连接", disabled: true },
    ...(webdavConfigs
      ?.filter((config) => config.is_connected)
      .map((config) => ({
        value: String(config.id),
        label: config.name,
      })) || []),
  ]

  return (
    <div className="admin-stack">
      <form onSubmit={handleCreate} className="settings-card admin-form-card">
        <div className="settings-card-header">媒体库</div>
        <div className="admin-form-grid library-form">
          <label>
            <span>名称</span>
            <Input value={name} onChange={(event) => setName(event.target.value)} placeholder="例如：电影库" />
          </label>
          <label>
            <span>类型</span>
            <TemplateSelect value={libType} options={libraryTypeOptions} onValueChange={(value) => setLibType(value as MediaKind)} ariaLabel="媒体库类型" />
          </label>
          <label>
            <span>来源</span>
            <TemplateSelect
              value={source}
              options={sourceOptions}
              onValueChange={(value) => {
                setSource(value as "local" | "webdav")
                setPath("")
                setWebdavId(null)
              }}
              ariaLabel="媒体库来源"
            />
          </label>
          <label>
            <span>{source === "local" ? "路径" : "连接"}</span>
            {source === "local" ? (
              <Input value={path} onChange={(event) => setPath(event.target.value)} placeholder="媒体文件夹路径" />
            ) : (
              <TemplateSelect
                value={webdavId ? String(webdavId) : ""}
                options={webdavOptions}
                onValueChange={(value) => {
                  setWebdavId(value ? Number(value) : null)
                  setPath("")
                }}
                ariaLabel="选择 WebDAV 连接"
              />
            )}
          </label>
          <Button type="submit" className="admin-submit" disabled={createMutation.isPending}>
            {createMutation.isPending ? <Loader2 className="h-4 w-4 animate-spin" /> : <Plus className="h-4 w-4" />}
            添加
          </Button>
        </div>

        {source === "webdav" && webdavId && <InlineWebDAVBrowser configId={webdavId} selectedPath={path} onSelect={(selectedPath) => setPath(selectedPath)} />}
      </form>

      <div className="settings-card">
        <div className="settings-card-header">已添加 {libraries?.length || 0}</div>
        {isLoading ? (
          <div className="admin-loading">
            <Loader2 className="h-6 w-6 animate-spin" />
          </div>
        ) : (
          <div className="admin-resource-list">
            {libraries?.map((library) => {
              const runningTask = getRunningTask(library.id)
              const libraryType = library.type as MediaKind
              return (
                <div key={library.id} className="settings-row admin-resource-row">
                  <div className="admin-resource-icon">
                    <HardDrive />
                  </div>
                  <div className="settings-row-left admin-resource-body">
                    <span className="settings-row-label">{library.name}</span>
                    <span className="settings-row-desc">{library.path}</span>
                  </div>
                  <div className="settings-row-right admin-row-actions">
                    <span className="admin-chip">{libraryTypeLabel[libraryType] || library.type}</span>
                    <span className="admin-chip">{library.source === "webdav" ? "WebDAV" : "本地"}</span>
                    {runningTask && <span className="admin-chip active">{runningTask.progress}%</span>}
                    <Button variant="secondary" size="sm" onClick={() => scanMutation.mutate(library.id)} disabled={!!runningTask}>
                      <FolderSync className="h-3.5 w-3.5" />
                      扫描
                    </Button>
                    <button className="admin-icon-button danger" onClick={() => deleteMutation.mutate(library.id)} aria-label={`删除 ${library.name}`}>
                      <Trash2 />
                    </button>
                  </div>
                </div>
              )
            })}
            {libraries?.length === 0 && <div className="admin-empty">尚未添加媒体库</div>}
          </div>
        )}
      </div>
    </div>
  )
}
