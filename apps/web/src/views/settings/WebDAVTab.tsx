import type { FormEvent } from "react"
import { useState } from "react"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { FolderOpen, Globe, Loader2, Plus, Trash2, Wifi, WifiOff } from "lucide-react"

import { createWebDAVConfig, deleteWebDAVConfig, getWebDAVConfigs, testWebDAVConfigById } from "@/api/endpoints"
import { WebDAVBrowser } from "@/components/media/WebDAVBrowser"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import type { WebDAVConfigCreate } from "@/types/media"

export function WebDAVTab() {
  const queryClient = useQueryClient()
  const { data: configs, isLoading } = useQuery({
    queryKey: ["webdav-configs"],
    queryFn: getWebDAVConfigs,
  })

  const createMutation = useMutation({
    mutationFn: (data: WebDAVConfigCreate) => createWebDAVConfig(data),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["webdav-configs"] }),
  })

  const deleteMutation = useMutation({
    mutationFn: (id: number) => deleteWebDAVConfig(id),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["webdav-configs"] }),
  })

  const [testing, setTesting] = useState(false)
  const [testResultMap, setTestResultMap] = useState<Record<number, string>>({})
  const [browsingConfigId, setBrowsingConfigId] = useState<number | null>(null)

  const [name, setName] = useState("")
  const [url, setUrl] = useState("")
  const [username, setUsername] = useState("")
  const [password, setPassword] = useState("")
  const [pathPrefix, setPathPrefix] = useState("")

  const handleCreate = (event: FormEvent) => {
    event.preventDefault()
    if (!name.trim() || !url.trim()) return
    createMutation.mutate({ name: name.trim(), url: url.trim(), username, password, path_prefix: pathPrefix.trim() || undefined })
    setName("")
    setUrl("")
    setUsername("")
    setPassword("")
    setPathPrefix("")
  }

  const handleConnect = async (configId: number) => {
    setTesting(true)
    try {
      const result = await testWebDAVConfigById(configId)
      setTestResultMap((previous) => ({ ...previous, [configId]: result.message }))
      if (result.success) {
        queryClient.invalidateQueries({ queryKey: ["webdav-configs"] })
      }
    } catch {
      setTestResultMap((previous) => ({ ...previous, [configId]: "连接测试失败" }))
    } finally {
      setTesting(false)
    }
  }

  return (
    <div className="admin-stack">
      <form onSubmit={handleCreate} className="settings-card admin-form-card">
        <div className="settings-card-header">WebDAV</div>
        <div className="admin-form-grid webdav-form">
          <label>
            <span>名称</span>
            <Input value={name} onChange={(event) => setName(event.target.value)} placeholder="例如：家庭 NAS" />
          </label>
          <label>
            <span>地址</span>
            <Input value={url} onChange={(event) => setUrl(event.target.value)} placeholder="WebDAV 地址" />
          </label>
          <label>
            <span>路径前缀</span>
            <Input value={pathPrefix} onChange={(event) => setPathPrefix(event.target.value)} placeholder="可选" />
          </label>
          <label>
            <span>用户名</span>
            <Input value={username} onChange={(event) => setUsername(event.target.value)} placeholder="用户名" />
          </label>
          <label>
            <span>密码</span>
            <Input value={password} onChange={(event) => setPassword(event.target.value)} placeholder="密码" type="password" />
          </label>
          <Button type="submit" className="admin-submit" disabled={createMutation.isPending}>
            {createMutation.isPending ? <Loader2 className="h-4 w-4 animate-spin" /> : <Plus className="h-4 w-4" />}
            添加
          </Button>
        </div>
      </form>

      <div className="settings-card">
        <div className="settings-card-header">连接 {configs?.length || 0}</div>
        {isLoading ? (
          <div className="admin-loading">
            <Loader2 className="h-6 w-6 animate-spin" />
          </div>
        ) : (
          <div className="admin-resource-list">
            {configs?.map((config) => (
              <div key={config.id} className="settings-row admin-resource-row">
                <div className={`admin-resource-icon ${config.is_connected ? "online" : ""}`}>{config.is_connected ? <Wifi /> : <WifiOff />}</div>
                <div className="settings-row-left admin-resource-body">
                  <span className="settings-row-label">{config.name}</span>
                  <span className="settings-row-desc">
                    {config.url}
                    {config.path_prefix ? config.path_prefix : ""}
                  </span>
                  {testResultMap[config.id] && (
                    <span className={testResultMap[config.id].includes("成功") ? "admin-inline-result success" : "admin-inline-result danger"}>
                      {testResultMap[config.id]}
                    </span>
                  )}
                </div>
                <div className="settings-row-right admin-row-actions">
                  <span className={config.is_connected ? "admin-chip success" : "admin-chip danger"}>{config.is_connected ? "已连接" : "未连接"}</span>
                  <Button variant="secondary" size="sm" onClick={() => handleConnect(config.id)} disabled={testing}>
                    <Globe className="h-3.5 w-3.5" />
                    {testing ? "连接中" : "连接"}
                  </Button>
                  {config.is_connected && (
                    <Button variant="secondary" size="sm" onClick={() => setBrowsingConfigId(config.id)}>
                      <FolderOpen className="h-3.5 w-3.5" />
                      浏览
                    </Button>
                  )}
                  <button className="admin-icon-button danger" onClick={() => deleteMutation.mutate(config.id)} aria-label={`删除 ${config.name}`}>
                    <Trash2 />
                  </button>
                </div>
              </div>
            ))}
            {configs?.length === 0 && <div className="admin-empty">尚未配置 WebDAV 连接</div>}
          </div>
        )}
      </div>

      {browsingConfigId !== null && <WebDAVBrowser configId={browsingConfigId} onClose={() => setBrowsingConfigId(null)} />}
    </div>
  )
}
