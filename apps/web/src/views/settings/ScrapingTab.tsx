import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { Ban, Check, Clock3, Loader2, Trash2, X } from "lucide-react"

import { cancelScrapeTask, deleteScrapeTask, getScrapeTasks } from "@/api/endpoints"
import { Button } from "@/components/ui/button"
import type { ScrapeTask } from "@/types/media"

const activeStatuses = ["pending", "running", "cancelling"]

export function ScrapingTab() {
  const queryClient = useQueryClient()
  const { data: tasks, isLoading } = useQuery({
    queryKey: ["scrape-tasks"],
    queryFn: getScrapeTasks,
    refetchInterval: (query) => {
      const taskData = query.state.data as ScrapeTask[] | undefined
      return taskData?.some((task) => activeStatuses.includes(task.status)) ? 2000 : false
    },
  })

  const deleteMutation = useMutation({
    mutationFn: (taskId: number) => deleteScrapeTask(taskId),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["scrape-tasks"] }),
  })

  const cancelMutation = useMutation({
    mutationFn: (taskId: number) => cancelScrapeTask(taskId),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["scrape-tasks"] }),
  })

  const getStatus = (task: ScrapeTask) => {
    if (task.status === "pending") return { icon: Clock3, tone: "muted", text: "等待" }
    if (task.status === "running") return { icon: Loader2, tone: "active", text: `${task.progress}%` }
    if (task.status === "cancelling") return { icon: Loader2, tone: "active", text: "取消中" }
    if (task.status === "cancelled") return { icon: Ban, tone: "muted", text: "已取消" }
    if (task.status === "completed") return { icon: Check, tone: "success", text: "完成" }
    return { icon: X, tone: "danger", text: task.error_message ? task.error_message.substring(0, 50) : "失败" }
  }

  const getTaskTitle = (task: ScrapeTask) => {
    if (task.type === "scan") return "媒体库扫描"
    if (task.type === "library") return "媒体库刮削"
    return "单片刮削"
  }

  return (
    <div className="settings-card">
      <div className="settings-card-header">任务 {tasks?.length || 0}</div>
      {isLoading ? (
        <div className="admin-loading">
          <Loader2 className="h-6 w-6 animate-spin" />
        </div>
      ) : (
        <div className="admin-resource-list">
          {tasks?.map((task) => {
            const status = getStatus(task)
            const StatusIcon = status.icon
            return (
              <div key={task.id} className="settings-row admin-resource-row">
                <div className={`admin-resource-icon ${status.tone}`}>
                  <StatusIcon className={["running", "cancelling"].includes(task.status) ? "animate-spin" : ""} />
                </div>
                <div className="settings-row-left admin-resource-body">
                  <span className="settings-row-label">
                    {getTaskTitle(task)}
                    {task.target_id ? ` #${task.target_id}` : ""}
                  </span>
                  <span className="settings-row-desc">
                    {new Date(task.created_at).toLocaleString()}
                    {task.total_items > 0 ? ` · ${task.completed_items}/${task.total_items}` : ""}
                  </span>
                </div>
                <div className="settings-row-right admin-row-actions">
                  <span className={`admin-chip ${status.tone}`}>{status.text}</span>
                  {activeStatuses.includes(task.status) && (
                    <Button variant="ghost" size="icon" onClick={() => cancelMutation.mutate(task.id)} aria-label={`取消任务 ${task.id}`}>
                      <Ban className="h-4 w-4 text-muted hover:text-red-400" />
                    </Button>
                  )}
                  <Button variant="ghost" size="icon" onClick={() => deleteMutation.mutate(task.id)} aria-label={`删除任务 ${task.id}`}>
                    <Trash2 className="h-4 w-4 text-muted hover:text-red-400" />
                  </Button>
                </div>
              </div>
            )
          })}
          {tasks?.length === 0 && <div className="admin-empty">暂无任务</div>}
        </div>
      )}
    </div>
  )
}
